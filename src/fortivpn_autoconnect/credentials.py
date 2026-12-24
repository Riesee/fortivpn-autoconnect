"""VPN password storage: macOS Keychain or Windows Credential Manager.

The password is never written to a file by this tool, never placed on a
command line and never logged.
"""

from __future__ import annotations

import contextlib
import getpass

from . import paths
from .config import Config


class CredentialError(RuntimeError):
    pass


def _keyring():
    try:
        import keyring
    except ImportError:  # pragma: no cover - declared as a Windows dependency
        raise CredentialError("the 'keyring' package is required on Windows: pip install keyring") from None
    return keyring


def has_password(cfg: Config) -> bool:
    if paths.IS_WINDOWS:
        return _keyring().get_password(cfg.keychain_service, cfg.vpn_username) is not None
    from . import keychain

    return keychain.has_password(cfg)


def get_password(cfg: Config) -> str:
    if paths.IS_WINDOWS:
        password = _keyring().get_password(cfg.keychain_service, cfg.vpn_username)
        if password is None:
            raise CredentialError("VPN password not found in Credential Manager. Run: fortivpn-autoconnect setup")
        return password
    from . import keychain

    try:
        return keychain.get_password(cfg)
    except keychain.KeychainError as exc:
        raise CredentialError(str(exc)) from None


def store_password_interactively(cfg: Config) -> None:
    if paths.IS_WINDOWS:
        password = getpass.getpass(f"VPN password for '{cfg.vpn_username}' (stored in Windows Credential Manager): ")
        if not password:
            raise CredentialError("empty password")
        _keyring().set_password(cfg.keychain_service, cfg.vpn_username, password)
        return
    from . import keychain

    try:
        keychain.store_password_interactively(cfg)
    except keychain.KeychainError as exc:
        raise CredentialError(str(exc)) from None


def delete_password(cfg: Config) -> None:
    if paths.IS_WINDOWS:
        keyring = _keyring()
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(cfg.keychain_service, cfg.vpn_username)
        return
    from . import keychain

    keychain.delete_password(cfg)
