"""Headless CPU synthesis. Stdout carries newline-delimited JSON messages."""

import base64
import json
import os
import sys
from pathlib import Path

from .voice_assets import ASSETS, verify_jessica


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
            import numpy as np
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
                samples, sample_rate = engine.create(text, voice="af_jessica", speed=1.0, lang="en-us")
                pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
                send(pcm=base64.b64encode(pcm).decode("ascii"), rate=sample_rate)
        except Exception as exc:
            send(error=str(exc))
            return 1
    return 0
