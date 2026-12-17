"""Headless CPU synthesis. Stdout carries newline-delimited JSON messages."""

import base64
import json
import logging
import os
import sys
from pathlib import Path

from .voice_assets import ASSETS, verify_jessica


LOGGER = logging.getLogger(__name__)


def _synthesize_pcm(engine, text: str) -> tuple[bytes, int]:
    import numpy as np
    from kokoro_onnx.config import SAMPLE_RATE

    if not any(character.isalnum() for character in text):
        return b"", SAMPLE_RATE

    # Kokoro's pause analysis can receive no frames after trimming a short utterance.
    for options in ({}, {"trim": False, "sentence_pause": 0, "clause_pause": 0}):
        try:
            samples, rate = engine.create(text, voice="af_jessica", speed=1.0, lang="en-us", **options)
        except ValueError as exc:
            reason = str(exc)
            if reason.startswith(("Nothing to synthesize", "No phonemes")):
                break
            if not reason.startswith("zero-size array to reduction"):
                raise
        else:
            if samples.size and np.isfinite(samples).all() and samples.any():
                return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes(), rate

    LOGGER.warning("Jessica produced no usable audio for a %d-character fragment", len(text))
    return b"", SAMPLE_RATE


def run(path: Path) -> int:
    # Keep third-party diagnostics off the protocol stream.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

        def send(**message):
            print(json.dumps(message), file=protocol, flush=True)

        try:
            if not verify_jessica(path):
                send(error="The Jessica download is incomplete or corrupt. Select Jessica to download it again.", repair=True)
                return 1
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            options = ort.SessionOptions()
            options.intra_op_num_threads = min(4, os.cpu_count() or 1)
            options.inter_op_num_threads = 1
            session = ort.InferenceSession(
                str(path / ASSETS[0][0]), sess_options=options, providers=["CPUExecutionProvider"]
            )
            engine = Kokoro.from_session(session, str(path / ASSETS[1][0]))
            if "af_jessica" not in engine.get_voices():
                raise RuntimeError("The installed voice pack is missing Jessica")
            send(ready=True)
            for line in sys.stdin:
                text = json.loads(line)["text"]
                pcm, sample_rate = _synthesize_pcm(engine, text)
                send(pcm=base64.b64encode(pcm).decode("ascii"), rate=sample_rate)
        except Exception as exc:
            send(error=str(exc))
            return 1
    return 0
