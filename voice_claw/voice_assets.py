"""Versioned local assets for the optional Jessica voice."""

from hashlib import file_digest, sha256
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Event
from urllib.request import urlopen

from platformdirs import user_data_path


ASSETS = (
    (
        "kokoro-v1.0.int8.onnx",
        "model-files-v1.1",
        114119327,
        "ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c",
    ),
    (
        "voices-v1.0.bin",
        "model-files-v1.0",
        28214398,
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
)
DOWNLOAD_BYTES = sum(asset[2] for asset in ASSETS)


def jessica_path() -> Path:
    return user_data_path("OpenClaw Voice", "OpenClaw") / "voices" / "jessica-int8-v1"


def bundled_jessica_path() -> Path | None:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "jessica_voice"
    return None


def jessica_installed(path: Path) -> bool:
    try:
        return all((path / name).stat().st_size == size for name, _, size, _ in ASSETS)
    except OSError:
        return False


def verify_jessica(path: Path) -> bool:
    try:
        for name, _, size, checksum in ASSETS:
            with (path / name).open("rb") as source:
                if (path / name).stat().st_size != size or file_digest(source, "sha256").hexdigest() != checksum:
                    return False
        return True
    except OSError:
        return False


def download_jessica(path: Path, cancel: Event, progress, *, repair: bool = False) -> None:
    if not repair and jessica_installed(path):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    context = None
    if getattr(sys, "frozen", False):
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    received = 0
    with TemporaryDirectory(dir=path.parent) as temp:
        staging = Path(temp) / path.name
        staging.mkdir()
        for name, release, size, checksum in ASSETS:
            if cancel.is_set():
                return
            url = f"https://github.com/thewh1teagle/kokoro-onnx/releases/download/{release}/{name}"
            digest = sha256()
            written = 0
            with urlopen(url, timeout=15, context=context) as response, (staging / name).open("wb") as output:
                while chunk := response.read(256 * 1024):
                    if cancel.is_set():
                        return
                    written += len(chunk)
                    if written > size:
                        raise ValueError(f"Unexpected size for {name}")
                    digest.update(chunk)
                    output.write(chunk)
                    received += len(chunk)
                    progress(received)
            if written != size or digest.hexdigest() != checksum:
                raise ValueError(f"Download verification failed for {name}")
        if not cancel.is_set() and (repair or not jessica_installed(path)):
            path.mkdir(exist_ok=True)
            for name, *_ in ASSETS:
                (staging / name).replace(path / name)
