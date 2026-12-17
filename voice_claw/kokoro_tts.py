"""Qt playback and lifetime management for the isolated Kokoro engine."""

import base64
import json
import logging
import math
import sys
from collections import deque
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, QProcess, QTimer
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink

from .voice import SentenceBuffer, _clean_for_tts


LOGGER = logging.getLogger(__name__)


class KokoroTTS(QObject):
    def __init__(self, path, on_error, on_audio_done, on_ready, parent=None):
        super().__init__(parent)
        self.path = path
        self.on_error = on_error
        self.on_audio_done = on_audio_done
        self.on_ready = on_ready
        self._buffer = SentenceBuffer()
        self._queued = deque()
        self._ready_audio = None
        self._in_flight = False
        self._ready = False
        self._process = None
        self._audio = None
        self._volume = 1.0
        self._device = None
        self.needs_repair = False
        self._failed_since_start = False
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(lambda: self._failed(self._process, "Jessica did not respond in time"))

    def warmup(self):
        if self._process is not None:
            return
        self._failed_since_start = False
        self.needs_repair = False
        process = QProcess(self)
        self._process = process
        process.readyReadStandardOutput.connect(lambda: self._read(process))
        process.readyReadStandardError.connect(
            lambda: LOGGER.debug("Kokoro: %s", bytes(process.readAllStandardError()).decode(errors="replace").strip())
        )
        process.errorOccurred.connect(lambda _: self._failed(process, process.errorString()))
        process.finished.connect(lambda *_: self._failed(process, "The Jessica worker exited"))
        process.finished.connect(process.deleteLater)
        args = ["--kokoro-worker", str(self.path)]
        if not getattr(sys, "frozen", False):
            args.insert(0, str(Path(__file__).resolve().parents[1] / "main.pyw"))
        process.start(sys.executable, args)
        self._timeout.start(60_000)

    def speak_delta(self, text, final=False):
        if self._failed_since_start:
            return
        for sentence in self._buffer.push(text, final=final):
            self.speak(sentence)

    def speak(self, text):
        if not self._failed_since_start and (text := _clean_for_tts(text).strip()):
            self._queued.append(text)
            self.warmup()
            self._pump()

    def is_busy(self):
        return bool(self._buffer.has_pending() or self._queued or self._in_flight or self._ready_audio or self._audio)

    def set_volume(self, volume: float) -> None:
        volume = min(1.0, max(0.0, volume)) if math.isfinite(volume) else 1.0
        self._volume = QAudio.convertVolume(
            volume,
            QAudio.VolumeScale.LogarithmicVolumeScale,
            QAudio.VolumeScale.LinearVolumeScale,
        )
        if self._audio is not None:
            self._audio.setVolume(self._volume)

    def stop(self):
        self._buffer.clear()
        self._queued.clear()
        self._ready_audio = None
        self._release_audio()
        if self._in_flight:
            self.shutdown()

    def shutdown(self):
        process, self._process = self._process, None
        self._ready = self._in_flight = False
        self._timeout.stop()
        self.stop()
        if process is not None:
            if process.state() == QProcess.ProcessState.NotRunning:
                process.deleteLater()
            else:
                process.kill()
                process.waitForFinished(1000)

    def _read(self, process):
        while process.canReadLine() and process is self._process:
            try:
                message = json.loads(bytes(process.readLine()))
                self._timeout.stop()
                if "error" in message:
                    self.needs_repair = message.get("repair", False)
                    self._failed(process, message["error"])
                    return
                elif message.get("ready"):
                    self._ready = True
                    self.on_ready()
                else:
                    self._in_flight = False
                    self._ready_audio = (base64.b64decode(message["pcm"]), message["rate"])
                self._pump()
                if not self.is_busy():
                    self.on_audio_done()
            except (KeyError, ValueError) as exc:
                self._failed(process, str(exc))

    def _pump(self):
        if self._ready_audio is not None and self._audio is None:
            pcm, rate = self._ready_audio
            self._ready_audio = None
            if pcm:
                self._play(pcm, rate)
        if self._ready and self._queued and not self._in_flight and self._ready_audio is None:
            self._in_flight = True
            self._process.write((json.dumps({"text": self._queued.popleft()}) + "\n").encode())
            self._timeout.start(60_000)

    def _play(self, pcm, rate):
        audio_format = QAudioFormat()
        audio_format.setSampleRate(rate)
        audio_format.setChannelCount(1)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        device = QBuffer(self)
        device.setData(pcm)
        device.open(QIODevice.OpenModeFlag.ReadOnly)
        audio = QAudioSink(audio_format, self)
        audio.setVolume(self._volume)
        self._device, self._audio = device, audio
        audio.stateChanged.connect(lambda state: self._audio_state(audio, state))
        audio.start(device)

    def _audio_state(self, audio, state):
        if audio is not self._audio:
            return
        if state == QAudio.State.IdleState:
            self._release_audio()
            self._pump()
            self.on_audio_done()
        elif state == QAudio.State.StoppedState and audio.error() != QAudio.Error.NoError:
            self._failed(self._process, "Could not play Jessica audio")

    def _release_audio(self):
        audio, self._audio = self._audio, None
        device, self._device = self._device, None
        if audio is not None:
            audio.stop()
            audio.deleteLater()
            device.close()
            device.deleteLater()

    def _failed(self, process, error):
        if process is self._process:
            self._failed_since_start = True
            self.shutdown()
            self.on_error(f"Jessica is unavailable: {error}")
