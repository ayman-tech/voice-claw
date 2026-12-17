#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ "$(uname -s):$(uname -m)" == Darwin:arm64 ]] || {
  echo "Build the macOS release on an Apple Silicon Mac." >&2
  exit 1
}

STAGING="$PWD/build/macos-release"
UV_PROJECT_ENVIRONMENT="$STAGING/venv" uv sync --locked --group macos-build
PYTHON="$STAGING/venv/bin/python"
VOICE="$STAGING/jessica_voice"
"$PYTHON" - "$VOICE" <<'PYTHON_ASSETS'
import sys
from pathlib import Path
from threading import Event

from voice_claw.voice_assets import download_jessica, verify_jessica

voice = Path(sys.argv[1])
if not verify_jessica(voice):
    download_jessica(voice, Event(), lambda _: None, repair=True)
if not verify_jessica(voice):
    raise SystemExit("Bundled Jessica asset verification failed")
PYTHON_ASSETS
curl -fsSL --retry 2 "https://raw.githubusercontent.com/hexgrad/kokoro/main/LICENSE" \
  -o "$VOICE/LICENSE"

# RealtimeSTT calls this on startup. Populate these assets at build time so
# wake-word initialization never attempts to write into the signed bundle.
"$PYTHON" -c 'from openwakeword.utils import download_models; download_models()'

ICONSET="$STAGING/Donna.iconset"
mkdir -p "$ICONSET"
sips -s format png "$PWD/assets/voice-claw.ico" --out "$STAGING/Donna.png" >/dev/null
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$STAGING/Donna.png" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  sips -z "$((size * 2))" "$((size * 2))" "$STAGING/Donna.png" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$STAGING/Donna.icns"

IDENTITY="${VOICECLAW_SIGNING_IDENTITY:--}"
set --
if [[ "$IDENTITY" != "-" ]]; then
  set -- --codesign-identity "$IDENTITY"
fi
"$PYTHON" -m PyInstaller --noconfirm --windowed --onedir \
  "$@" \
  --name Donna --osx-bundle-identifier com.openclaw.donna \
  --workpath "$STAGING/pyinstaller" --specpath "$STAGING" \
  --paths "$PWD" --distpath "$PWD/dist/release" \
  --icon "$STAGING/Donna.icns" \
  --add-data "$PWD/assets/melanie11/playback:assets/melanie11/playback" \
  --add-data "$PWD/assets/voice-claw.ico:assets" \
  --add-data "$PWD/models/wake/hey_donna.onnx:models/wake" \
  --add-data "$VOICE:jessica_voice" \
  --collect-data openwakeword --hidden-import openwakeword.model \
  --collect-data RealtimeSTT --collect-data faster_whisper \
  --hidden-import RealtimeSTT.transcription_engines.faster_whisper_engine \
  --hidden-import faster_whisper \
  --collect-data espeakng_loader \
  --collect-data kokoro_onnx \
  --collect-binaries espeakng_loader \
  --collect-data certifi --hidden-import PySide6.QtMultimedia \
  "$PWD/main.pyw"

APP="$PWD/dist/release/Donna.app"
PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Add :NSMicrophoneUsageDescription string Donna uses the microphone to transcribe your voice." "$PLIST"
plutil -replace LSMinimumSystemVersion -string 14.0 "$PLIST"

if [[ "$IDENTITY" == "-" ]]; then
  codesign --force --sign - "$APP"
else
  codesign --force --options runtime --timestamp --sign "$IDENTITY" "$APP"
fi
codesign --verify --deep --strict "$APP"

ARCHIVE="$PWD/dist/release/Donna-macOS-arm64.zip"
if [[ -e "$ARCHIVE" ]]; then
  rm "$ARCHIVE"
fi
ditto -c -k --keepParent "$APP" "$ARCHIVE"
if [[ -n "${VOICECLAW_NOTARY_PROFILE:-}" ]]; then
  [[ "$IDENTITY" != "-" ]] || { echo "Notarization requires a Developer ID signing identity." >&2; exit 1; }
  xcrun notarytool submit "$ARCHIVE" --keychain-profile "$VOICECLAW_NOTARY_PROFILE" --wait
  xcrun stapler staple "$APP"
  rm "$ARCHIVE"
  ditto -c -k --keepParent "$APP" "$ARCHIVE"
fi
echo "Built $ARCHIVE"
