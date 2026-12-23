"""PySide6 desktop application."""

from __future__ import annotations

import asyncio
from pathlib import Path
from concurrent.futures import Future
from dataclasses import replace
import logging
import math
import os
import re
import sys
import threading
import time

from .config import WAKE_SENSITIVITY_ENV, load_config, load_dotenv, save_voice_settings
from .app_logging import setup_logging
from .openclaw_client import ENGLISH_ONLY_PREFIX, ChatFrame, GatewayRequestError, OpenClawClient, extract_text
from .gateway_credentials import load_gateway_token, save_gateway_token
from .assistant_text import AssistantTextTracker
from .voice import STTService
from .cues import CuePlayer
from .kokoro_tts import KokoroTTS
from .activity_overlay import ActivityOverlay, VOICE_STATE_COLORS
from .voice_assets import DOWNLOAD_BYTES, bundled_jessica_path, download_jessica, jessica_installed, jessica_path


LOGGER = logging.getLogger(__name__)

# The Gateway may pass through internal citation IDs without source metadata.
_CITATION_MARKER = re.compile(r"\ue200cite(?=\ue202|\ue201|$)[^\ue200\ue201\r\n]*(?:\ue201|$)")
_PARTIAL_CITATION_MARKER = re.compile(r"\ue200(?:c(?:i(?:t)?)?)?$")
_MARKDOWN_IMAGE = re.compile(r"<img\b[^>]*>")

class AsyncRunner:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="openclaw-async", daemon=True)
        self.thread.start()

    def submit(self, coro: object) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def stop(self) -> None:
        async def _cancel_all() -> None:
            for task in asyncio.all_tasks(self.loop):
                if not task.done():
                    task.cancel()
            self.loop.stop()

        asyncio.run_coroutine_threadsafe(_cancel_all(), self.loop)
        self.thread.join(timeout=3)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()


_DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #101018;
    color: #e9e6f1;
    selection-background-color: #5b437e;
    selection-color: #fffaff;
}
QLabel#title {
    color: #f1edf8;
    font-size: 25px;
    font-weight: 700;
}
QWidget#header_rule { background-color: #282533; }
QLabel#status_label {
    color: #aaa2b8;
    font-size: 12px;
}
QPushButton {
    background-color: #292236;
    color: #f2e9fe;
    border: 1px solid #443551;
    border-radius: 11px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 600;
}
QPushButton:hover { background-color: #382b4b; border-color: #695183; }
QPushButton:pressed { background-color: #211a2d; }
QPushButton:disabled { color: #81798d; background-color: #1b1924; border-color: #312b3a; }
QPushButton#connect_button, QPushButton#settings_button {
    padding: 0;
    min-width: 36px;
}
QPushButton#connect_button {
    background-color: #c5a5f5;
    color: #251a35;
    border-color: #c5a5f5;
}
QPushButton#connect_button:hover { background-color: #d5bbfb; border-color: #d5bbfb; }
QPushButton#connect_button:pressed { background-color: #ae8bdf; border-color: #ae8bdf; }
QPushButton#connect_button[gatewayConnected="true"] { background-color: #192b28; border-color: #3a7963; }
QPushButton#connect_button[gatewayConnected="true"]:hover { background-color: #25413a; }
QPushButton#connect_button[gatewayConnected="true"]:pressed { background-color: #13231e; }
QPushButton#connect_button:disabled { color: #81798d; background-color: #1b1924; border-color: #312b3a; }
QPushButton#settings_button { background-color: transparent; border-color: #383141; color: #ccc4da; }
QPushButton#settings_button:hover { background-color: #262031; border-color: #685479; }
QPushButton:focus, QPushButton#connect_button:focus, QPushButton#settings_button:focus { border-color: #ead8ff; }
QPushButton#mic_button {
    background-color: #29213f;
    border: 1px solid #554474;
    border-radius: 28px;
    min-width: 54px;
    padding: 0;
}
QPushButton#mic_button:hover { background-color: #382950; border-color: #8266ac; }
QPushButton#mic_button:pressed { background-color: #221932; }
QPushButton#mic_button:disabled { background-color: #131320; border-color: #26243a; }
QPushButton#mic_button[voiceState="listening"] { background-color: #132b25; border-color: #3a7963; }
QPushButton#mic_button[voiceState="thinking"] { background-color: #342718; border-color: #896231; }
QPushButton#mic_button[voiceState="thinking"]:hover { background-color: #44321d; }
QPushButton#mic_button[voiceState="speaking"] { background-color: #332449; border-color: #7957a3; }
QPushButton#mic_button[voiceState="speaking"]:hover { background-color: #43305e; }
QPushButton#mic_button:focus { border-color: #ead8ff; }
QLabel#settings_heading { color: #f1edf8; font-size: 16px; font-weight: 600; }
QLabel#settings_hint { color: #b1a7c1; font-size: 13px; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: #382f47; }
QSlider::handle:horizontal { width: 14px; margin: -5px 0; border-radius: 7px; background: #c5a5f5; }
QSlider::handle:horizontal:disabled { background: #71667e; }
QSlider::handle:horizontal:focus { border: 1px solid #f1e2ff; }
QProgressBar::chunk { background: #bf92ff; }
QLineEdit:focus { border: 1px solid #bf92ff; }
QScrollArea#chat, QScrollArea#chat > QWidget {
    background-color: #101018;
    border: none;
}
QWidget#chat_container { background-color: #101018; }
QLabel#bubble_user {
    background-color: #192b28;
    color: #e3f1ea;
    border: 1px solid #29443d;
    border-radius: 15px;
    padding: 10px 14px;
    font-size: 14px;
}
QLabel#bubble_assistant {
    background-color: #211c2c;
    color: #ebe5f4;
    border: 1px solid #342a42;
    border-radius: 15px;
    padding: 10px 14px;
    font-size: 14px;
}
QLabel#chat_activity {
    background-color: transparent;
    font-size: 13px;
    padding: 7px 14px;
}
QLabel#chat_activity[voiceState="listening"] { color: #4ae4b2; }
QLabel#chat_activity[voiceState="thinking"] { color: #ffbe58; }
QScrollBar:vertical {
    background: #101018;
    width: 5px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #3b3149;
    border-radius: 2px;
    min-height: 20px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def run() -> int:
    from PySide6.QtCore import QObject, QRectF, QSize, QTimer, Qt, QUrl, Signal
    from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QTextDocument
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QDialogButtonBox,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSlider,
        QVBoxLayout,
        QWidget,
    )
    load_dotenv()  # before logging, so VOICECLAW_LOG_LEVEL from .env takes effect
    setup_logging()
    LOGGER.info("Starting OpenClaw Voice")

    class UiBridge(QObject):
        connected = Signal(object)
        history = Signal(object)
        fallback_history = Signal(object)
        sent = Signal(object)
        aborted = Signal(object)
        delta = Signal(object)
        error = Signal(str)
        user_text = Signal(str)
        stt_ready = Signal()
        stt_wake = Signal()
        stt_done = Signal()
        stt_followup_end = Signal()
        tts_audio_done = Signal()
        run_ended = Signal()
        hotkey_ptt = Signal()
        gateway_disconnected = Signal(str)
        voice_progress = Signal(int)
        voice_downloaded = Signal(str)

    # --------------------------------------------------------------- chat ----

    class ChatWidget(QScrollArea):
        """Scrollable chat bubble area — user right, assistant left."""

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.setObjectName("chat")
            self.setWidgetResizable(True)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

            self._container = QWidget()
            self._container.setObjectName("chat_container")
            self._vbox = QVBoxLayout(self._container)
            self._vbox.setContentsMargins(10, 10, 10, 10)
            self._vbox.setSpacing(8)
            self._vbox.addStretch()
            self.setWidget(self._container)

            self._assistant_label: QLabel | None = None
            self._assistant_text: str = ""
            self._activity_row: QWidget | None = None
            self._activity_label: QLabel | None = None
            self._follow_latest = True
            bar = self.verticalScrollBar()
            bar.valueChanged.connect(self._update_follow_latest)
            bar.rangeChanged.connect(self._follow_scroll_range)

        def _make_label(self, object_name: str, text: str = "") -> QLabel:
            label = QLabel(text)
            label.setObjectName(object_name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            return label

        def _make_row(self, label: QLabel, role: str) -> QWidget:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(0)
            if role == "user":
                rl.addStretch(1)        # 10% gap on left
                rl.addWidget(label, 9)  # 90% bubble
            else:
                rl.addWidget(label, 9)  # 90% bubble
                rl.addStretch(1)        # 10% gap on right
            return row

        def add_user(self, text: str) -> None:
            self._assistant_label = None
            self._assistant_text = ""
            self.set_activity(None)
            self._add_message("user", text)
            self.scroll_to_latest()

        def start_assistant(self) -> None:
            self._assistant_label = self._add_message("assistant", "")
            self._assistant_text = ""

        def append_assistant(self, text: str) -> None:
            if self._assistant_label is None:
                self.start_assistant()
            self._assistant_text += text
            self._set_assistant_text(self._assistant_label, self._assistant_text)

        def _set_assistant_text(self, label: QLabel, text: str) -> None:
            text = _PARTIAL_CITATION_MARKER.sub("", _CITATION_MARKER.sub("", text))
            document = QTextDocument()
            label.ensurePolished()
            document.setDefaultFont(label.font())
            features = QTextDocument.MarkdownFeature
            document.setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
            # Remove image resources before the label lays out Gateway-provided content.
            markup = _MARKDOWN_IMAGE.sub("", document.toHtml())
            label.setText(markup.replace("color:#0000ff", "color:#bf92ff"))

        def _open_assistant_link(self, target: str) -> None:
            url = QUrl(target)
            if url.isValid() and url.scheme() in ("https", "http") and url.host():
                QDesktopServices.openUrl(url)

        def _add_message(self, role: str, text: str) -> QLabel:
            label = self._make_label(f"bubble_{role}", text)
            if role == "assistant":
                label.setTextFormat(Qt.TextFormat.RichText)
                label.setTextInteractionFlags(
                    label.textInteractionFlags() | Qt.TextInteractionFlag.LinksAccessibleByMouse
                    | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
                )
                label.linkActivated.connect(self._open_assistant_link)
                self._set_assistant_text(label, text)
            row = self._make_row(label, role)
            index = self._vbox.count() - int(self._activity_row is not None)
            self._vbox.insertWidget(index, row)
            return label

        def replace_history(self, messages: list[tuple[str, str]]) -> None:
            self._assistant_label = None
            self._assistant_text = ""
            while self._vbox.count() > 1 + int(self._activity_row is not None):
                item = self._vbox.takeAt(1)
                item.widget().hide()
                item.widget().deleteLater()
            for role, text in messages:
                self._add_message(role, text)
            self.scroll_to_latest()

        def set_activity(self, state: str | None) -> None:
            text = {"listening": "Listening…", "thinking": "Thinking…"}.get(state)
            if text:
                if self._activity_label is None:
                    self._activity_label = self._make_label("chat_activity")
                    self._activity_row = self._make_row(self._activity_label, "assistant")
                    self._vbox.addWidget(self._activity_row)
                self._activity_label.setProperty("voiceState", state)
                self._activity_label.style().unpolish(self._activity_label)
                self._activity_label.style().polish(self._activity_label)
                self._activity_label.setText(text)
            elif self._activity_row is not None:
                self._vbox.removeWidget(self._activity_row)
                self._activity_row.hide()
                self._activity_row.deleteLater()
                self._activity_row = self._activity_label = None

        def scroll_to_latest(self) -> None:
            bar = self.verticalScrollBar()
            self._follow_latest = True
            bar.setValue(bar.maximum())

        def _update_follow_latest(self, value: int) -> None:
            self._follow_latest = self.verticalScrollBar().maximum() - value <= 24

        def _follow_scroll_range(self, _minimum: int, maximum: int) -> None:
            # Qt can recalculate the range more than once as wrapped text is laid out.
            if self._follow_latest and not self.verticalScrollBar().isSliderDown():
                self.verticalScrollBar().setValue(maximum)

    class HeaderIconButton(QPushButton):
        def __init__(self, *, settings: bool = False) -> None:
            super().__init__()
            self._settings = settings
            self.setObjectName("settings_button" if settings else "connect_button")
            self.setFixedSize(38, 36)
            if settings:
                self.setAccessibleName("Settings")
                self.setToolTip("Settings")
            else:
                self.set_connected(False)

        def set_connected(self, connected: bool) -> None:
            label = "Disconnect" if connected else "Connect"
            self.setAccessibleName(label)
            self.setToolTip(label)
            self.setProperty("gatewayConnected", connected)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

        def paintEvent(self, event) -> None:
            super().paintEvent(event)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            color = QColor("#ccc4da" if self._settings else "#251a35")
            if self.property("gatewayConnected"):
                color = QColor(VOICE_STATE_COLORS["listening"])
            if not self.isEnabled():
                color = QColor("#81798d")
            pen = QPen(color, 1.7)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            if self._settings:
                painter.drawEllipse(QRectF(-5.5, -5.5, 11, 11))
                painter.drawEllipse(QRectF(-2, -2, 4, 4))
                for _ in range(8):
                    painter.drawLine(0, -8, 0, -6)
                    painter.rotate(45)
            else:
                painter.drawArc(QRectF(-6.5, -5.5, 13, 13), 128 * 16, 284 * 16)
                painter.drawLine(0, -8, 0, 0)

    class MicButton(QPushButton):
        def __init__(self) -> None:
            super().__init__()
            self.setObjectName("mic_button")
            self.setFixedSize(56, 56)
            self.set_turn_state("disconnected")

        def set_turn_state(self, state: str) -> None:
            self._stop = state in ("thinking", "speaking", "stopping")
            listening = state == "listening"
            self.setEnabled(state in ("ready", "thinking", "speaking"))
            label = "Listening" if listening else "Speak"
            if self._stop:
                label = "Interrupt and speak"
            self.setAccessibleName(label)
            self.setToolTip(label)
            if self.property("voiceState") != state:
                self.setProperty("voiceState", state)
                self.style().unpolish(self)
                self.style().polish(self)
            self.update()

        def paintEvent(self, event) -> None:
            super().paintEvent(event)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            color = QColor("#e4d6ff" if self.isEnabled() else "#77738c")
            accent = VOICE_STATE_COLORS.get(self.property("voiceState"))
            if accent:
                color = QColor(accent)
            if self._stop:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(-7, -7, 14, 14), 2, 2)
            else:
                pen = QPen(color, 2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawRoundedRect(QRectF(-3.5, -10, 7, 13), 3.5, 3.5)
                painter.drawArc(QRectF(-7, -7, 14, 14), 0, -180 * 16)
                painter.drawLine(0, 7, 0, 11)

    # ------------------------------------------------------------- window ----

    class MainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.config = load_config()
            self.runner = AsyncRunner()
            self.bridge = UiBridge()
            self.client: OpenClawClient | None = None
            self._connect_future: Future | None = None
            self._abort_future: Future | None = None
            self._token_to_save: str | None = None
            self._voice_cancel = None
            self._repair_jessica = False
            self.tts = KokoroTTS(
                jessica_path(), self._jessica_failed, self.bridge.tts_audio_done.emit,
                self._jessica_ready, self,
            )
            self.tts.set_volume(self.config.speech_volume)
            self.activity_overlay = ActivityOverlay()
            self.stt = STTService(self.config, self.bridge.error.emit)
            self.cues = CuePlayer(self)
            self._cue_generation = 0
            self.pending_assistant_text = ""
            self.text_tracker = AssistantTextTracker()
            self._turn_sent_at = 0.0
            self._turn_first_text_at = 0.0
            self._history_future: Future | None = None
            self._transcript_session: tuple[str, str] | None = None
            self._turn_state = "disconnected"
            self._discard_reply = False
            self._fallback_future = None
            self.tts_flush_timer = QTimer(self)
            self.tts_flush_timer.setSingleShot(True)
            self.tts_flush_timer.setInterval(600)
            self.tts_flush_timer.timeout.connect(self.flush_tts_tail)
            self._run_done = False
            # Lets speaker audio and room reverb decay before the mic reopens for a follow-up.
            self._followup_timer = QTimer(self)
            self._followup_timer.setSingleShot(True)
            self._followup_timer.setInterval(500)
            self._followup_timer.timeout.connect(self._begin_followup)
            self.response_timeout_timer = QTimer(self)
            self.response_timeout_timer.setSingleShot(True)
            self.response_timeout_timer.setInterval(60_000*3) # 3min timeout
            self.response_timeout_timer.timeout.connect(self._on_response_timeout)
            self.setWindowTitle("Donna")
            self.resize(520, 600)
            self.setMinimumSize(380, 320)
            self._build_ui()
            self._connect_bridge()
            self._sync_fields_from_config()
            self._register_hotkey()
            QTimer.singleShot(0, self._prepare_jessica)

        def _connect_bridge(self) -> None:
            self.bridge.connected.connect(self._after_connect)
            self.bridge.history.connect(self._after_history)
            self.bridge.sent.connect(self._after_send)
            self.bridge.aborted.connect(self._after_abort)
            self.bridge.delta.connect(self.handle_delta)
            self.bridge.error.connect(self.show_error, Qt.ConnectionType.QueuedConnection)
            self.bridge.user_text.connect(self.send_user_text)
            self.bridge.stt_ready.connect(self._on_stt_initialized)
            self.bridge.stt_wake.connect(self._on_stt_ready)
            self.bridge.stt_done.connect(self._on_stt_done)
            self.bridge.stt_followup_end.connect(self._on_followup_end)
            self.bridge.tts_audio_done.connect(self._on_tts_audio_done)
            self.bridge.run_ended.connect(self._on_run_ended)
            self.bridge.fallback_history.connect(self._after_fallback_history)
            self.bridge.hotkey_ptt.connect(self._on_hotkey_ptt)
            self.bridge.gateway_disconnected.connect(self._on_gateway_disconnected)
            self.bridge.voice_progress.connect(self._show_voice_progress)
            self.bridge.voice_downloaded.connect(self._voice_download_finished)

        def _build_ui(self) -> None:
            root = QWidget()
            root.setObjectName("root")
            layout = QVBoxLayout(root)
            layout.setContentsMargins(22, 16, 22, 16)
            layout.setSpacing(6)

            top_bar = QHBoxLayout()
            top_bar.setSpacing(12)

            title = QLabel("Donna")
            title.setObjectName("title")
            title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._title_label = title

            self.connect_button = HeaderIconButton()
            settings_button = HeaderIconButton(settings=True)
            settings_button.clicked.connect(self._open_settings)

            icon = QApplication.windowIcon()
            if not icon.isNull():
                brand = QLabel()
                brand.setPixmap(icon.pixmap(QSize(36, 36), self.devicePixelRatioF()))
                top_bar.addWidget(brand)
            top_bar.addWidget(title)
            top_bar.addStretch()
            top_bar.addWidget(settings_button)
            top_bar.addWidget(self.connect_button, alignment=Qt.AlignmentFlag.AlignRight)
            layout.addLayout(top_bar)
            layout.addSpacing(5)
            header_rule = QWidget()
            header_rule.setObjectName("header_rule")
            header_rule.setFixedHeight(1)
            layout.addWidget(header_rule)

            voice_row = QHBoxLayout()
            self.voice_retry_button = QPushButton("Retry voice setup")
            self.voice_retry_button.hide()
            self.voice_retry_button.clicked.connect(self._prepare_jessica)
            voice_row.addWidget(self.voice_retry_button)
            self.voice_cancel_button = QPushButton("Cancel")
            self.voice_cancel_button.setVisible(False)
            self.voice_cancel_button.clicked.connect(self._cancel_voice_download)
            voice_row.addWidget(self.voice_cancel_button)
            layout.addLayout(voice_row)
            self.voice_progress = QProgressBar()
            self.voice_progress.setRange(0, 100)
            self.voice_progress.setVisible(False)
            layout.addWidget(self.voice_progress)
            self.voice_status = QLabel()
            self.voice_status.setWordWrap(True)
            self.voice_status.setVisible(False)
            layout.addWidget(self.voice_status)

            layout.addSpacing(6)

            self.chat = ChatWidget()
            layout.addWidget(self.chat, stretch=1)

            self.status = QLabel("Disconnected")
            self.status.setObjectName("status_label")
            self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.status.setWordWrap(True)
            layout.addWidget(self.status)

            self.mic_button = MicButton()
            self.mic_button.clicked.connect(self._on_mic_clicked)
            layout.addWidget(self.mic_button, alignment=Qt.AlignmentFlag.AlignHCenter)

            self.summary = ""
            self.connect_button.clicked.connect(self._on_connect_button)
            self.setCentralWidget(root)

        def _set_turn_state(self, state: str) -> None:
            self._turn_state = state
            self.activity_overlay.set_state(state)
            self.chat.set_activity(state)
            self.mic_button.set_turn_state(state)

        def _on_mic_clicked(self) -> None:
            if self._turn_state == "ready":
                self.start_transcription()
            elif self._turn_state in ("thinking", "speaking"):
                self._interrupt_reply()

        def _set_ready(self) -> None:
            self._stop_cues()
            self._set_turn_state("ready")
            self.set_status("")
            self.stt.resume()

        def _on_stt_done(self) -> None:
            # STT turn produced no text (noise, or wake word with no speech) — back to ready.
            if self._turn_state in ("listening", "thinking"):
                self.stt.pause()
                self._play_cue("retry", self._set_ready)

        def _on_tts_audio_done(self) -> None:
            # "Stream stop" also fires between chunks of one reply, so re-check once audio settles.
            QTimer.singleShot(300, self._maybe_finish_speaking)

        def _maybe_finish_speaking(self) -> None:
            if self._turn_state != "speaking" or self._followup_timer.isActive():
                return
            if not self._run_done or self.tts.is_busy() or self.tts_flush_timer.isActive():
                return
            if self.config.followup_seconds > 0 and self.stt.wake_enabled and self.client and self.client.connected:
                self._followup_timer.start()
            else:
                self._set_ready()

        def _begin_followup(self) -> None:
            if self._turn_state != "speaking" or not self.client or not self.client.connected:
                return
            LOGGER.info("Opening follow-up window: %.1fs", self.config.followup_seconds)
            self._set_turn_state("listening")
            self.set_status("")
            self.stt.trigger_manual(followup_timeout=self.config.followup_seconds)

        def _on_followup_end(self) -> None:
            if self._turn_state == "listening":
                self._set_ready()  # silent: no "say that again" cue

        def _sync_fields_from_config(self) -> None:
            session = self._transcript_session[1] if self._transcript_session else self.config.active_session_key()
            self.summary = (
                f"{self.config.gateway_url} | session {session} | "
                f"STT {self.config.stt_model}/{self.config.stt_device} | "
                "TTS Jessica"
            )
            self._title_label.setToolTip(self.summary)

        def _show_session(self, gateway_url: str, session_key: str) -> None:
            session = (gateway_url, session_key)
            if self._transcript_session != session:
                self._transcript_session = session
                self._history_future = None
                self.chat.replace_history([])
                self._sync_fields_from_config()

        def _sync_config_from_fields(self) -> None:
            self.config = load_config()
            self.tts.set_volume(self.config.speech_volume)
            self._sync_fields_from_config()

        def _open_settings(self) -> None:
            config = load_config()
            overridden = bool(os.environ.get(WAKE_SENSITIVITY_ENV))
            dialog = QDialog(self)
            dialog.setWindowTitle("Donna Settings")
            dialog.setMinimumWidth(390)
            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(22, 20, 22, 18)
            layout.setSpacing(10)

            def add_slider(label: str, initial: int, minimum: int, maximum: int) -> QSlider:
                heading = QLabel(label)
                heading.setObjectName("settings_heading")
                value = QLabel()
                header = QHBoxLayout()
                header.addWidget(heading, stretch=1)
                header.addWidget(value)
                layout.addLayout(header)

                slider = QSlider(Qt.Orientation.Horizontal)
                slider.setAccessibleName(label)
                slider.setRange(minimum, maximum)
                slider.setPageStep(10)
                slider.setValue(initial)
                value.setText(f"{slider.value()}%")
                slider.valueChanged.connect(lambda percent: value.setText(f"{percent}%"))
                layout.addWidget(slider)
                return slider

            volume = config.speech_volume
            volume_slider = add_slider(
                "Speaking volume", round(100 * volume) if math.isfinite(volume) else 100, 0, 100
            )
            initial_volume = volume_slider.value()
            layout.addSpacing(10)

            # The detector compares confidence against a threshold, so a lower
            # threshold corresponds to higher sensitivity in the interface.
            threshold = config.wake_word_sensitivity
            wake_slider = add_slider(
                "Wake word sensitivity", round(100 * (1 - threshold)) if math.isfinite(threshold) else 50, 1, 99
            )
            initial_wake = wake_slider.value()
            wake_slider.setEnabled(not overridden)

            labels = QHBoxLayout()
            fewer = QLabel("Fewer false wakes")
            easier = QLabel("Easier to wake")
            fewer.setObjectName("settings_hint")
            easier.setObjectName("settings_hint")
            labels.addWidget(fewer)
            labels.addStretch()
            labels.addWidget(easier)
            layout.addLayout(labels)

            hint = QLabel(
                f"Controlled by {WAKE_SENSITIVITY_ENV}."
                if overridden else "Changes take effect the next time you connect."
            )
            hint.setWordWrap(True)
            hint.setObjectName("settings_hint")
            layout.addWidget(hint)
            layout.addSpacing(4)

            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save)
            layout.addWidget(buttons)
            buttons.rejected.connect(dialog.reject)
            save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
            save_button.setEnabled(False)

            def changes() -> dict[str, float]:
                updates = {}
                if volume_slider.value() != initial_volume:
                    updates["speech_volume"] = volume_slider.value() / 100
                if not overridden and wake_slider.value() != initial_wake:
                    updates["wake_word_sensitivity"] = (100 - wake_slider.value()) / 100
                return updates

            def update_save_button(_value: int) -> None:
                save_button.setEnabled(bool(changes()))

            def save() -> None:
                updates = changes()
                try:
                    save_voice_settings(updates)
                except (OSError, ValueError):
                    LOGGER.exception("Could not save voice settings")
                    QMessageBox.warning(dialog, "Could not save settings", "Donna could not write its settings file.")
                    return
                if "speech_volume" in updates:
                    self.config = replace(self.config, speech_volume=updates["speech_volume"])
                    self.tts.set_volume(self.config.speech_volume)
                dialog.accept()

            volume_slider.valueChanged.connect(update_save_button)
            wake_slider.valueChanged.connect(update_save_button)
            buttons.accepted.connect(save)
            dialog.exec()
            dialog.deleteLater()

        def _voice_message(self, message):
            self.voice_status.setText(message)
            self.voice_status.setVisible(bool(message))

        def _prepare_jessica(self):
            self.voice_retry_button.hide()
            if self._voice_cancel is not None:
                return
            if self.client is None:
                self.connect_button.setEnabled(False)
            cache = jessica_path()
            bundled = bundled_jessica_path()
            repair = self._repair_jessica
            if not repair:
                for path in (cache, bundled):
                    if path is not None and jessica_installed(path):
                        self._start_jessica(path)
                        return
            cancel = threading.Event()
            self._voice_cancel = cancel
            self.voice_progress.setValue(0)
            self.voice_progress.show()
            self.voice_cancel_button.show()
            self._voice_message("Downloading Jessica (136 MiB)…")
            bridge = self.bridge

            def download():
                error = ""
                try:
                    download_jessica(cache, cancel, bridge.voice_progress.emit, repair=repair)
                except Exception as exc:
                    LOGGER.exception("Jessica download failed")
                    error = str(exc)
                if not getattr(self, "_closing", False):
                    bridge.voice_downloaded.emit(error)

            threading.Thread(target=download, name="jessica-download", daemon=True).start()

        def _show_voice_progress(self, received):
            self.voice_progress.setValue(received * 100 // DOWNLOAD_BYTES)

        def _cancel_voice_download(self):
            if self._voice_cancel is not None:
                self._voice_cancel.set()
                self.voice_cancel_button.setEnabled(False)
                self._voice_message("Canceling Jessica download…")

        def _voice_download_finished(self, error):
            canceled = self._voice_cancel.is_set()
            self._voice_cancel = None
            self.voice_progress.hide()
            self.voice_cancel_button.hide()
            self.voice_cancel_button.setEnabled(True)
            if canceled or error:
                self._voice_message("Download canceled." if canceled else f"Jessica download failed. {error}")
                self.voice_retry_button.show()
                return
            self._repair_jessica = False
            self._start_jessica(jessica_path())

        def _start_jessica(self, path):
            self._voice_message("Loading Jessica…")
            self.tts.path = path
            self.tts.warmup()

        def _jessica_ready(self):
            if self.client is None:
                self.connect_button.setEnabled(True)
            self._voice_message("")
            self.voice_retry_button.hide()

        def _jessica_failed(self, error):
            self._repair_jessica = self.tts.needs_repair
            self._voice_message(error)
            self.voice_retry_button.show()
            self._on_tts_audio_done()

        def _on_connect_button(self) -> None:
            if self.client is None:
                self.connect_gateway()
            else:
                self.disconnect_gateway()

        def connect_gateway(self, *, retry_token: str | None = None) -> None:
            self._sync_config_from_fields()
            session = self.config.active_session_key()
            self._show_session(self.config.gateway_url, session)
            self.connect_button.setEnabled(False)
            self.set_status("Connecting...")
            self._close_client()
            token = retry_token or load_gateway_token(self.config.gateway_url) or self.config.auth_token
            self._token_to_save = retry_token
            self.client = OpenClawClient(
                replace(
                    self.config, session_key=session, auth_token=token,
                    auth_password="" if retry_token else self.config.auth_password,
                ),
                on_chat=self.bridge.delta.emit,
                on_run_ended=self.bridge.run_ended.emit,
                on_disconnect=self.bridge.gateway_disconnected.emit,
            )
            future = self.runner.submit(self.client.connect())
            self._connect_future = future
            future.add_done_callback(self.bridge.connected.emit)

        def _after_connect(self, future: Future) -> None:
            if future is not self._connect_future or self.client is None:
                return
            self._connect_future = None
            token_to_save, self._token_to_save = self._token_to_save, None
            client = self.client
            try:
                future.result()
            except GatewayRequestError as exc:
                self._reset_to_disconnected()
                if exc.detail_code in ("AUTH_TOKEN_MISSING", "AUTH_TOKEN_MISMATCH") or (
                    exc.detail_code == "DEVICE_IDENTITY_REQUIRED"
                    and not (client.config.auth_token or client.config.auth_password)
                ):
                    self._prompt_gateway_token(invalid=bool(client.config.auth_token))
                else:
                    self.show_error(f"Gateway connection failed: {exc}")
                return
            except Exception as exc:
                LOGGER.exception("Gateway connection failed")
                self._reset_to_disconnected()
                self.show_error(f"Gateway connection failed: {exc}")
                return
            self.connect_button.set_connected(True)
            self.connect_button.setEnabled(True)
            self._set_turn_state("warming")
            self.set_status("Starting speech recognition…")
            if token_to_save and not save_gateway_token(client.config.gateway_url, token_to_save):
                self._voice_message("Connected. The token could not be saved to the credential store.")
            self.load_history()
            self.stt = STTService(self.config, self.bridge.error.emit)
            self.stt.start(
                on_text=self.bridge.user_text.emit,
                on_idle=self.bridge.stt_done.emit,
                on_wake=self.bridge.stt_wake.emit,
                on_followup_end=self.bridge.stt_followup_end.emit,
                on_ready=self.bridge.stt_ready.emit,
            )

        def _on_stt_initialized(self) -> None:
            if self.client and self.client.connected and self._turn_state == "warming":
                self._set_ready()

        def _prompt_gateway_token(self, *, invalid: bool) -> None:
            dialog = QInputDialog(self)
            dialog.setWindowTitle("OpenClaw Gateway Token")
            message = "The Gateway rejected the token." if invalid else "The Gateway requires a token."
            dialog.setLabelText(f"{message}\nPaste your OpenClaw Gateway token to connect.")
            dialog.setTextEchoMode(QLineEdit.EchoMode.Password)
            dialog.setOkButtonText("Connect")
            if dialog.exec() and (token := dialog.textValue().strip()):
                self.connect_gateway(retry_token=token)
            dialog.deleteLater()

        def disconnect_gateway(self) -> None:
            previous_state = self._turn_state
            self._stop_cues()
            self._cancel_reply()
            self.tts.stop()
            self.connect_button.setEnabled(False)
            self._set_turn_state("disconnected")
            self.set_status("Disconnecting…")
            self.stt.shutdown()
            if previous_state == "stopping":
                return  # The abort already in flight will finish disconnecting the window.
            if self.client and previous_state in ("thinking", "speaking"):
                self._abort_reply()
            else:
                self._reset_to_disconnected()

        def load_history(self) -> None:
            if not self.client:
                return
            future = self.runner.submit(self.client.history())
            self._history_future = future
            future.add_done_callback(self.bridge.history.emit)

        def _after_history(self, future: Future) -> None:
            if future is not self._history_future:
                return
            self._history_future = None
            try:
                response = future.result()
            except Exception as exc:
                # Informational only; never worth a modal dialog.
                LOGGER.warning("Could not load history: %r", exc)
                return
            payload = response.get("payload", {}) if isinstance(response, dict) else {}
            messages = payload.get("messages") if isinstance(payload, dict) else None
            if not isinstance(messages, list):
                return
            transcript = []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                role = message.get("role")
                if role not in ("user", "assistant", "model"):
                    continue
                text = extract_text(message.get("content") or message.get("text") or message.get("body"))
                if role == "user":
                    text = text.removeprefix(ENGLISH_ONLY_PREFIX)
                if text.strip():
                    transcript.append(("user" if role == "user" else "assistant", text))
            self.chat.replace_history(transcript)
            LOGGER.info("History loaded: %s visible messages", len(transcript))

        def _on_run_ended(self) -> None:
            self.response_timeout_timer.stop()
            if self._discard_reply:
                return
            self._run_done = True
            QTimer.singleShot(400, self._maybe_finish_speaking)
            if self._turn_sent_at:
                LOGGER.info(
                    "Turn summary: reply_chars=%s skipped_replays=%s total=%.2fs",
                    len(self.pending_assistant_text),
                    self.text_tracker.skipped,
                    time.monotonic() - self._turn_sent_at,
                )
                self._turn_sent_at = 0.0  # runs end more than once; summarise a turn once
            if self.pending_assistant_text:
                return
            if not self.client:
                return
            LOGGER.info("Run ended with no streamed text — scheduling fallback history fetch in 0.5 s")
            QTimer.singleShot(500, self._fetch_fallback_history)

        def _fetch_fallback_history(self) -> None:
            if self._discard_reply or self.pending_assistant_text:
                return
            if not self.client:
                return
            LOGGER.info("Fetching last 10 messages for fallback reply")
            future = self.runner.submit(self.client.history(limit=10))
            self._fallback_future = future
            future.add_done_callback(self.bridge.fallback_history.emit)

        def _after_fallback_history(self, future: Future) -> None:
            if self._discard_reply or future is not self._fallback_future or self.pending_assistant_text:
                return
            self._fallback_future = None
            try:
                response = future.result()
            except Exception as exc:
                LOGGER.warning("Fallback history fetch failed: %s", exc)
                self._finish_empty_reply()
                return
            payload = response.get("payload", {}) if isinstance(response, dict) else {}
            messages = payload.get("messages", []) if isinstance(payload, dict) else []
            LOGGER.info(
                "Fallback history: got=%s roles=%s stop_reasons=%s",
                len(messages),
                [m.get("role") for m in messages if isinstance(m, dict)],
                [m.get("stopReason") for m in messages if isinstance(m, dict)],
            )
            for item in reversed(messages):
                if not isinstance(item, dict):
                    continue
                role = item.get("role", "")
                if role == "user":
                    # Everything older than this turn's message is a previous answer; speaking
                    # it would answer the old question again.
                    break
                if role not in {"assistant", "model"}:
                    continue
                stop_reason = item.get("stopReason", "")
                raw_content = item.get("body") or item.get("content") or item.get("text") or item
                LOGGER.info(
                    "Fallback history candidate: role=%s stopReason=%s content_preview=%r",
                    role, stop_reason, repr(raw_content)[:200],
                )
                body = extract_text(raw_content)
                LOGGER.info("Fallback history: body_chars=%s", len(body))
                if not body:
                    continue
                self.chat.start_assistant()
                self.chat.append_assistant(body)
                self.stt.pause()
                self._stop_cues()
                self._set_turn_state("speaking")
                self.set_status("")
                self.tts.speak(body)
                return
            self._finish_empty_reply()

        def _finish_empty_reply(self) -> None:
            if self._run_done and self._turn_state == "thinking":
                error = self.status.text()
                self._set_ready()
                self.set_status(error or "OpenClaw returned no reply.")

        def _stop_cues(self) -> None:
            self._followup_timer.stop()  # every path that supersedes a turn also cancels a pending follow-up
            self._cue_generation += 1
            self.cues.stop()

        def _play_cue(self, kind: str, done=None) -> None:
            self._stop_cues()
            generation = self._cue_generation

            def finished() -> None:
                if generation == self._cue_generation and done:
                    done()

            self.cues.play(kind, finished)

        def start_transcription(self) -> None:
            self.tts.stop()
            self._on_stt_ready()

        def _on_stt_ready(self) -> None:
            if not self.client or not self.client.connected or self._turn_state != "ready":
                return
            self.tts.stop()
            self._listen_for_turn()

        def _listen_for_turn(self) -> None:
            self.stt.pause()
            self._set_turn_state("listening")
            self.chat.scroll_to_latest()
            self.set_status("")
            self._play_cue("listening", self._begin_listening)

        def _begin_listening(self) -> None:
            self.stt.trigger_manual()

        def send_user_text(self, text: str) -> None:
            if self._turn_state != "listening" or not self.client or not self.client.connected:
                return
            self.stt.pause()
            self.tts.stop()  # a new turn supersedes anything still queued or playing from the last one
            session = self.config.active_session_key()
            if self.client.config.session_key != session:
                self.client.config = replace(self.client.config, session_key=session)
                self.client.active_run_id = None
                self._show_session(self.client.config.gateway_url, session)
            self._discard_reply = False
            self._fallback_future = None
            self.pending_assistant_text = ""
            self._run_done = False
            self._history_future = None
            self.text_tracker.reset()
            self._turn_sent_at = time.monotonic()
            self._turn_first_text_at = 0.0
            self.chat.add_user(text)
            LOGGER.info("Sending transcribed user text: chars=%s", len(text))
            self._set_turn_state("thinking")
            self.set_status("")
            self._play_cue("thinking")
            self.response_timeout_timer.start()
            future = self.runner.submit(self.client.send_text(text))
            future.add_done_callback(self.bridge.sent.emit)

        def _after_send(self, future: Future) -> None:
            try:
                future.result()
            except Exception as exc:
                LOGGER.exception("Could not send message")
                self._cancel_reply()
                self.show_error(f"Could not send message: {exc}")
                if self.client and self.client.connected and self._turn_state == "thinking":
                    self._set_ready()
                return

        def _on_response_timeout(self) -> None:
            if self._turn_state != "thinking":
                return
            if not self.client or not self.client.connected:
                LOGGER.warning("Response timeout — connection is dead, resetting")
                self._on_gateway_disconnected("Response timeout with disconnected gateway")
                return
            LOGGER.warning("Response timeout — falling back to history fetch")
            self._fetch_fallback_history()

        def handle_delta(self, frame: ChatFrame) -> None:
            if self._discard_reply:
                return
            text_to_append = self.text_tracker.feed(frame)
            final = frame.terminal

            if text_to_append:
                if not self.pending_assistant_text:
                    self._turn_first_text_at = time.monotonic()
                    if self._turn_sent_at:
                        LOGGER.info("Latency: first reply text %.2fs after send", self._turn_first_text_at - self._turn_sent_at)
                    self.response_timeout_timer.stop()
                    self.stt.pause()
                    self._stop_cues()
                    self._set_turn_state("speaking")
                    self.set_status("")
                    self.chat.start_assistant()
                self.pending_assistant_text += text_to_append
                self.chat.append_assistant(text_to_append)
                self.tts.speak_delta(text_to_append, final=final)
                if not final:
                    self.tts_flush_timer.start()
            if final:
                if frame.state == "error":
                    LOGGER.warning("Run failed: %s", frame.error)
                    if not self.pending_assistant_text:
                        self.set_status(f"Error: {frame.error or 'run failed'}")
                self.response_timeout_timer.stop()
                self.tts_flush_timer.stop()
                self.tts.speak_delta("", final=True)
            # pending_assistant_text is cleared by send_user_text at the start of the next turn,
            # keeping it non-empty here so _on_run_ended's guard fires correctly and skips the
            # fallback history fetch (which would re-speak the same response).

        def flush_tts_tail(self) -> None:
            LOGGER.info("Flushing TTS after assistant stream idle")
            self.tts.speak_delta("", final=True)

        def _interrupt_reply(self) -> None:
            if not self.client or not self.client.connected:
                return
            self._stop_cues()
            self._cancel_reply()
            self.tts.stop()
            if self._run_done:
                self._listen_for_turn()
                return
            self._set_turn_state("stopping")
            self.set_status("Stopping…")
            self._abort_reply()

        def _abort_reply(self) -> None:
            future = self.runner.submit(self.client.abort())
            self._abort_future = future
            future.add_done_callback(self.bridge.aborted.emit)

        def _cancel_reply(self) -> None:
            self._discard_reply = True
            self._fallback_future = None
            self.tts_flush_timer.stop()
            self.response_timeout_timer.stop()

        def _close_client(self) -> None:
            # Close the websocket so a dropped or replaced client stops delivering events;
            # otherwise every reconnect leaves another live client and replies get doubled.
            client, self.client = self.client, None
            self._connect_future = None
            self._abort_future = None
            self._token_to_save = None
            self._history_future = None
            if client is not None:
                self.runner.submit(client.close())

        def _reset_to_disconnected(self) -> None:
            self._stop_cues()
            self._cancel_reply()
            self.tts.stop()
            self.stt.shutdown()
            self._close_client()
            self._set_turn_state("disconnected")
            self.connect_button.set_connected(False)
            self.connect_button.setEnabled(True)
            self.set_status("Disconnected")

        def _on_gateway_disconnected(self, reason: str) -> None:
            self.response_timeout_timer.stop()
            LOGGER.warning("Gateway connection lost: %s", reason)
            was_connected = self._turn_state != "disconnected" and self.connect_button.isEnabled()
            self._reset_to_disconnected()
            if was_connected:
                self._play_cue("disconnected")
            self.set_status(f"Connection lost — click Connect to reconnect")

        def _after_abort(self, future: Future) -> None:
            if future is not self._abort_future:
                return
            self._abort_future = None
            disconnecting = self._turn_state == "disconnected"
            try:
                future.result()
            except Exception as exc:
                LOGGER.exception("Abort failed")
                self._reset_to_disconnected()
                self.set_status(f"Connection lost — click Connect to reconnect ({exc})")
                return
            if disconnecting:
                self._reset_to_disconnected()
            elif self._turn_state == "stopping" and self.client and self.client.connected:
                self._listen_for_turn()

        def set_status(self, text: str) -> None:
            self.status.setText(text)
            self.status.setVisible(bool(text))

        def show_error(self, message: str) -> None:
            LOGGER.error(message)
            self.set_status(message)
            QMessageBox.warning(self, "OpenClaw Voice", message)

        def _on_hotkey_ptt(self) -> None:
            if self._turn_state == "ready":
                self.start_transcription()

        def _register_hotkey(self) -> None:
            self._hotkey_handle = None
            self._hotkey_listener = None
            if sys.platform == "darwin":
                # keyboard module triggers CFData assertion crash on macOS; use pynput instead
                try:
                    from pynput import keyboard as pynput_kb
                    self._hotkey_listener = pynput_kb.GlobalHotKeys(
                        {"<ctrl>+<shift>+z": self.bridge.hotkey_ptt.emit}
                    )
                    self._hotkey_listener.start()
                    LOGGER.info("Global hotkey registered via pynput: Ctrl+Shift+Z")
                except Exception as exc:
                    LOGGER.warning("Could not register global hotkey: %s", exc)
            else:
                try:
                    import keyboard
                    self._hotkey_handle = keyboard.add_hotkey(
                        "ctrl+shift+z", self.bridge.hotkey_ptt.emit, suppress=False
                    )
                    LOGGER.info("Global hotkey registered: Ctrl+Shift+Z")
                except Exception as exc:
                    LOGGER.warning("Could not register global hotkey: %s", exc)

        def closeEvent(self, event: object) -> None:
            self._closing = True
            self._cancel_voice_download()
            self.activity_overlay.set_state("disconnected")
            self.activity_overlay.close()
            self._stop_cues()
            self.tts.shutdown()
            if self._hotkey_handle is not None:
                try:
                    import keyboard
                    keyboard.remove_hotkey(self._hotkey_handle)
                except Exception:
                    pass
            if self._hotkey_listener is not None:
                try:
                    self._hotkey_listener.stop()
                except Exception:
                    pass
            if self.client:
                future = self.runner.submit(self.client.close())
                try:
                    future.result(timeout=2)
                except Exception:
                    pass
            self.stt.shutdown()
            self.runner.stop()
            super().closeEvent(event)

    app = QApplication(sys.argv)
    app.setStyleSheet(_DARK_STYLESHEET)
    _icon_path = Path(__file__).parent.parent / "assets" / "donna-icon.png"
    if _icon_path.exists():
        app.setWindowIcon(QIcon(str(_icon_path)))
    window = MainWindow()
    window.show()
    return app.exec()
