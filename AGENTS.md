# VoiceClaw architecture

VoiceClaw is a third-party desktop voice companion for OpenClaw, branded Donna in the app. It uses the computer’s microphone and speakers. VoiceClaw handles wake detection, transcription, playback, and the desktop interaction. OpenClaw owns the conversation session, selects its model, runs the agent and its tools, and returns text through the Gateway. Model compatibility comes from using OpenClaw’s text chat interface, independent of the model provider’s voice features.

```text
Microphone → RealtimeSTT / faster-whisper → user text
           → OpenClaw Gateway WebSocket → OpenClaw session / model / tools
           → chat events → AssistantTextTracker → transcript + Kokoro Jessica → speakers
```

## Code map

| File | Responsibility |
| --- | --- |
| `main.pyw`, `pyproject.toml` | Both `uv run main.pyw` and the `voice-claw` console entry point call `voice_claw.app.run`. Python 3.12+ with dependencies managed by uv. |
| `voice_claw/app.py` | PySide6 window, scrollable transcript and temporary chat activity, connection lifecycle, hotkey, and voice turn orchestration. `MainWindow`, `ChatWidget`, and `UiBridge` are defined inside `run()`. `AsyncRunner` hosts the Gateway asyncio loop on a background thread. `UiBridge` carries normal worker events to the Qt UI thread. |
| `voice_claw/activity_overlay.py` | Click-through floating window that mirrors the conversation state during active turns and hides at idle. |
| `voice_claw/config.py` | `AppConfig`, `.env` loader, and per-user `settings.json` via `platformdirs`. For mapped settings, nonempty shell values take precedence over `.env`, saved values, and defaults. The Connect action reloads settings. |
| `voice_claw/openclaw_client.py` | Gateway request construction, authentication and handshake, async reader, request-ID correlation, active-run filtering, and `ChatFrame` parsing. |
| `voice_claw/assistant_text.py` | Pure `AssistantTextTracker` logic reconciles cumulative snapshots, incremental deltas, replacements, and terminal text to avoid repeated transcript and speech. |
| `voice_claw/voice.py` | Persistent `STTService` recorder and listener thread, optional openWakeWord, `SentenceBuffer`, shared with Kokoro. |
| `voice_claw/kokoro_tts.py`, `voice_claw/kokoro_worker.py`, `voice_claw/voice_assets.py` | Download and verify the optional Jessica assets, run CPU-only INT8 inference in a subprocess, and play results through Qt. Stopping active synthesis or closing Donna shuts down the worker. |
| `voice_claw/cues.py` | Qt `QSoundEffect` plays interruptible acknowledgments, thinking, retry, and connection-loss clips from `assets/melanie11/playback/`. `scripts/prepare_voice_cues.py` generates trimmed WAVs from the original clips. |
| `voice_claw/app_logging.py` | Daily logs under `logs/`, basic credential redaction, and additional diagnostic text at `VOICECLAW_LOG_LEVEL=DEBUG`. |

## Gateway contract and session ownership

- The client connects to `VOICECLAW_GATEWAY_URL` (default `ws://127.0.0.1:18789`), waits for `connect.challenge`, and requests protocol v4 with `chat-only-assistant-text`. The handshake uses `VOICECLAW_TOKEN` and/or `VOICECLAW_PASSWORD` when configured.
- When `daily_session_reset_start` is configured, Donna appends the local conversation date to the base session key. The date changes at 4 a.m. and is resolved on connect and before each send. The underlying OpenClaw policy is independent of Donna’s daily routing.
- `chat.send` uses `VOICECLAW_SESSION_KEY` (default `webchat:voice-desktop`), the transcript with an English and concise-speech instruction, and a generated idempotency key. The client expects the key to be used as the run ID and registers it before sending so that early events can be matched. `chat.abort` targets the session and active run when available.
- The send payload has no model selector. `model`, `agent_id`, `message_channel`, and `device_id` are stored config fields with no role in the current Gateway requests. Model selection follows the OpenClaw session. Adding a model picker or agent switching requires checking the Gateway’s session and routing capabilities.
- The reader forwards `chat` frames for the active run. `status` is progress only. `final`, `aborted`, and `error` are terminal, and the run-ended callback fires once per active run. Agent lifecycle and tool event streams are outside the reply path.
- Cumulative text is authoritative when present. For delta-only frames the tracker reconstructs the current text from `deltaText` and `replace`. It emits appendable text for both the transcript and TTS, so a Gateway rewrite cannot retract speech that has already played. Missing streamed text can trigger a delayed `chat.history` fallback. The transcript loads recent OpenClaw session history on connect and appends subsequent turns. Listening and Thinking are temporary rows.

## Voice turn lifecycle

1. After connection, the app prewarms the speech services. Clicking **Speak**, pressing `Ctrl+Shift+Z`, or triggering the optional “Hey Donna” model starts a turn. The hotkey uses `pynput` on macOS and `keyboard` elsewhere. With wake disabled or its model file missing, the app uses manual activation.
2. The microphone pauses for the acknowledgment. On completion, the recorder clears queued audio and starts listening. RealtimeSTT transcribes locally with language fixed to English. The defaults are `base.en` on CPU with `int8` and 0.8 seconds of post-speech silence.
3. The finished transcript pauses capture and starts the Gateway request and thinking cue. First response text interrupts the cue and clears the Thinking row and updates the overlay to Speaking. `SentenceBuffer` sends complete sentences to Kokoro as they arrive and flushes remaining text after 600 ms of stream inactivity or at a terminal frame.
4. Gateway completion and playback completion are independent. The app checks that the run ended, TTS is idle, and the flush timer is inactive before opening the mic. In wake mode, `VOICECLAW_FOLLOWUP_SECONDS` defaults to six seconds after a short audio decay delay. An empty follow-up returns silently to wake detection. A value of `0` disables the follow-up window.
5. Clicking **Stop** during thinking or speaking stops local playback and requests `chat.abort`. Unexpected Gateway loss pauses capture, resets connection state, and plays a loss cue. The user reconnects with Connect.

## Running and verification

- From the repository root, run `uv sync` and `uv run main.pyw`. A live voice smoke test requires a separately running OpenClaw Gateway, microphone access, and the Jessica voice assets. `.env.example` and `ENV_CONFIG_MAP` describe the current config names. Additional macOS Accessibility permission may be needed for the global hotkey.
- `scripts/build_macos_app.sh` creates `dist/Donna.app` as a launcher that points back to this checkout and its virtual environment. README mentions older names and UI steps, including `main.py`, `CLAW_TOKEN`, and a token entry field. Follow the entry point and config above for current behavior.
- `scripts/build_macos_release.sh` builds a standalone Apple Silicon macOS release with the Jessica voice assets. Source launches download those assets to user data when needed. Kokoro runs with ONNX Runtime's CPU provider.
- Run the local checks with `.venv/bin/python -m unittest discover -s tests` or `uv run python -m unittest discover -s tests`. The `tests/` directory is git-ignored and may be absent in another checkout. Where available, it covers configuration, cue behavior, speech helpers, Gateway request/event handling, and recorded Gateway event replay. These checks exercise protocol and orchestration pieces without requiring live audio or a live Gateway.
