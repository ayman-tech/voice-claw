# VoiceClaw

Cross-Platform desktop voice companion for conversation with OpenClaw Agent

The MVP is local-first:

- Push-to-talk voice input, or hands-free with the "Hey Donna" wake word (openWakeWord).
- RealtimeSTT with faster-whisper for transcription.
- OpenClaw Gateway/WebChat WebSocket for session chat.
- Local CPU speech with Kokoro INT8 and the English Jessica voice.
- A compact activity overlay for listening, thinking, and speaking.

![ss2](assets/ss2.png) ![ss3](assets/ss3.png)

## Architecture

```text
┌──────────────────────────────┐
│        PySide6 Desktop       │
│  settings, transcript, PTT   │
└───────────────┬──────────────┘
                │
                │ starts/stops workers
                ▼
┌──────────────────────────────┐        ┌──────────────────────────────┐
│       Voice Input Worker     │        │      Voice Output Worker     │
│ RealtimeSTT + faster-whisper │        │      Kokoro INT8 (CPU)     │
│ microphone -> transcript text│        │ assistant text -> speaker    │
└───────────────┬──────────────┘        └──────────────▲───────────────┘
                │                                      │
                │ user text                            │ streamed reply text
                ▼                                      │
┌──────────────────────────────┐   WebSocket JSON-RPC  │
│    OpenClaw Gateway Client   │◄──────────────────────┘
│chat.history/send/abort/events│
└───────────────┬──────────────┘
                │
                │ ws://127.0.0.1:18789
                ▼
┌──────────────────────────────┐
│      OpenClaw Gateway        │
│existing agent + session store│
└──────────────────────────────┘
```

## Install

Install uv from [Astral UV](https://docs.astral.sh/uv/getting-started/installation/)

```powershell
uv sync
```

Start OpenClaw separately:

```powershell
openclaw gateway
```

Optionally set the Gateway token through the environment:

```powershell
cd voice-claw
Copy-Item .env.example .env # windows
cp .env.example .env # linux or macOS
```

Edit .env and set CLAW_TOKEN. The app reads .env automatically.

```powershell
make run
```

## Wake word ("Hey Donna")

Wake word detection runs locally with [openWakeWord](https://github.com/dscripka/openWakeWord)
whenever Donna is ready. The mic is closed while Donna is thinking or speaking.
Use **Speak** or **Ctrl+Shift+Z** to start a turn manually.

After Donna finishes speaking, the mic stays open for a follow-up window (6 s by default), so you
can keep talking without saying "Hey Donna". If you say nothing, it quietly returns to wake word
mode with no cue. Set `VOICECLAW_FOLLOWUP_SECONDS` to change the window, or `0` to always require
the wake word. The window only applies when a wake word model is loaded.

Donna plays a short Melanie acknowledgment on wake-up or manual activation. Wait
for it to finish before speaking: microphone capture pauses during the clip to
avoid transcribing Donna herself. A randomly selected thinking phrase plays once
when a request is sent and stops as soon as the answer starts. Empty speech or a
wake-word timeout plays “Say that again?” and returns to Ready; say “Hey Donna”
or click **Speak** to retry. Unexpected connection loss plays “I lost the connection.”
Intentional disconnects and normal response completion are silent.

Source recordings are in `assets/melanie11/`. The app uses trimmed WAV copies in
`assets/melanie11/playback/`; after replacing an MP3, regenerate them with
`.venv/bin/python scripts/prepare_voice_cues.py`. Original recordings are preserved.


There is no pretrained "hey donna" model, so train one (synthetic data, no recordings needed) with the
openWakeWord automatic training Colab notebook, then save the result as `models/wake/hey_donna.onnx`.
Until that file exists the app runs push-to-talk only. To try the wiring first, point
`VOICECLAW_WAKE_MODEL` at a bundled model such as `hey_jarvis_v0.1.onnx` from the installed
`openwakeword/resources/models` folder.

Settings: `VOICECLAW_WAKE_WORD=0` disables it, `VOICECLAW_WAKE_SENSITIVITY` (default 0.5) tunes
false triggers vs misses. The base openWakeWord models download automatically on first launch.

## macOS App

### Standalone Apple Silicon release

```sh
bash scripts/build_macos_release.sh
```

The release build produces `dist/release/Donna.app` and `Donna-macOS-arm64.zip`
for Apple Silicon Macs running macOS 14 or later. The Jessica assets are bundled so speech synthesis works offline. OpenClaw still runs separately. The build support uses a
separate virtual environment under `build/macos-release`.

When running from a checkout, Donna automatically downloads the Jessica assets
(136 MiB) on first launch and caches them for offline use. On a standalone
install, Gateway settings can be supplied in
`~/Library/Application Support/OpenClaw Voice/settings.json` with
`gateway_url`, `auth_token`, and `session_key` as needed.

For a public release, set `VOICECLAW_SIGNING_IDENTITY` to the Developer ID
Application identity and `VOICECLAW_NOTARY_PROFILE` to the configured
`notarytool` Keychain profile before building. With neither set, the script
creates an ad-hoc signed local test build.

### Launcher for a local checkout

To create a double-clickable macOS app bundle:

```sh
scripts/build_macos_app.sh
```

This creates:

```text
dist/VoiceClaw.app
```

You can open it from Finder, or copy it to `/Applications`. The app bundle launches the project through `.venv/bin/python`, loads `.env` from the project folder, and re-runs `uv sync` if the virtual environment is missing.

On first launch, macOS may ask for microphone permission. To use the global `Ctrl+Shift+Z` hotkey, also allow VoiceClaw in **System Settings > Privacy & Security > Accessibility**. Clicking **Speak** works without Accessibility permission.

## Getting The Gateway Token

OpenClaw usually stores the Gateway token in `~/.openclaw/openclaw.json` under `gateway.auth.token`.

Fastest option:

```powershell
openclaw dashboard
```

If you do not have a token yet, generate one:

```powershell
openclaw doctor --generate-gateway-token
```

Then restart or let the Gateway reload, and paste the token into this app's `Token` field.

Alternatively, set `CLAW_TOKEN` in your shell or `.env`. The app uses `CLAW_TOKEN` automatically and it takes precedence over any token saved through the UI.

You can also inspect the config manually:

```powershell
Get-Content $HOME\.openclaw\openclaw.json # windows
cat ~\.openclaw\openclaw.json # linux or macOS
```

Look for:

```json
{
  "gateway": {
    "auth": {
      "mode": "token",
      "token": "paste-this-value-into-the-app"
    }
  }
}
```

## How To Use

### Setup (once per session)

1. Start the Gateway and run the app:
   
   ```powershell
   openclaw gateway
   make run
   ```
2. Click **Connect**. Recent messages from the session appear in the transcript.

### Each conversation turn

1. **Click Speak or press `Ctrl+Shift+Z`**. A temporary **Listening…** line appears in the chat.
   Wait about a second before speaking; the app clears any audio echo first.
2. **Speak your message** naturally, then stop talking.
   The app detects when you stop speaking and shows **Thinking…** below your message.
3. **Wait for the reply.** Simple responses take 5–15 seconds; tool-use responses (weather, search, etc.) can take 20–40 seconds.
4. The reply appears in the transcript and is spoken aloud.
   Status returns to `Ready` when done.
5. Repeat from step 1.

The corner overlay follows the same turn. It appears for listening, thinking,
and speaking, then hides when Donna is ready or disconnected. It leaves mouse
and keyboard input with the app underneath it.

### Daily conversations

Set `daily_session_reset_start` in Donna's `settings.json`, or
`VOICECLAW_DAILY_SESSION_RESET_START` in `.env`, to the first reset date
in `YYYY-MM-DD` format. Starting at 4 a.m. local time on that date, Donna uses
a separate OpenClaw thread for each day. The first voice turn after 4 a.m.
uses the new thread even if Donna was open overnight. Past threads can be
found in OpenClaw using the configured session key and the date suffix.

## Manual Smoke Checklist

1. Start OpenClaw Gateway and run `make run`.
2. Wait for Jessica to finish setting up, then click **Connect**.
3. Click **Speak** or say “Hey Donna.” Verify the overlay appears without taking focus.
4. Speak, then confirm the transcript and Jessica's reply. Verify the overlay follows the turn and the automatic follow-up opens silently.
5. Click **Stop** during a reply to stop the audio and abort the OpenClaw run.

## Tests

The unit tests cover pure config, Gateway request shaping, event parsing, and sentence buffering.

```powershell
python -m unittest discover -s tests
```

## Logs

The app writes a daily log file to:

```text
logs/YYYY-MM-DD.log
```

A new file is created each day the app starts. Files older than 14 days are deleted automatically on startup. Tokens and passwords are redacted before log lines are written. If Gateway connection or message sending fails, this file is the first thing to inspect.

## Language and speech

Donna uses English for both Whisper transcription and Kokoro speech. Each voice
turn also asks OpenClaw for a concise English reply.
