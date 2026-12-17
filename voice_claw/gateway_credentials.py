"""Store Gateway tokens in the operating system credential store."""

import logging
import sys

from keyring.errors import KeyringError


LOGGER = logging.getLogger(__name__)
SERVICE = "Donna OpenClaw Gateway"


def _credential_store():
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        raise KeyringError("An operating system credential store is unavailable")
    return Keyring()


def load_gateway_token(gateway_url: str) -> str | None:
    try:
        return _credential_store().get_password(SERVICE, gateway_url)
    except (KeyringError, OSError):
        LOGGER.warning("Could not read the Gateway token from the credential store")
        return None


def save_gateway_token(gateway_url: str, token: str) -> bool:
    try:
        _credential_store().set_password(SERVICE, gateway_url, token)
    except (KeyringError, OSError):
        LOGGER.warning("Could not save the Gateway token in the credential store")
        return False
    return True
