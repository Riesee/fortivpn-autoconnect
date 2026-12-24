"""VPN password storage in the macOS login Keychain.

The password is never written to disk by this tool, never placed on a command
line, and never logged. ``security`` prompts for it interactively.
"""

from __future__ import annotations

import subprocess

from . import system
from .config import Config


class KeychainError(RuntimeError):
    pass


def has_password(cfg: Config) -> bool:
    result = subprocess.run(
        [system.SECURITY, "find-generic-password", "-s", cfg.keychain_service, "-a", cfg.vpn_username],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def get_password(cfg: Config) -> str:
    result = subprocess.run(
        [system.SECURITY, "find-generic-password", "-s", cfg.keychain_service, "-a", cfg.vpn_username, "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise KeychainError("VPN password not found in the Keychain. Run: fortivpn-autoconnect setup")
    return result.stdout.rstrip("\n")


def store_password_interactively(cfg: Config) -> None:
    """``-w`` as the last argument makes ``security`` prompt for the password (no echo, not in argv)."""
    print(f"Enter the VPN password for '{cfg.vpn_username}' (stored in your login Keychain):")
    result = subprocess.run(
        [system.SECURITY, "add-generic-password", "-U", "-s", cfg.keychain_service, "-a", cfg.vpn_username, "-w"],
        check=False,
    )
    if result.returncode != 0:
        raise KeychainError("could not store the password in the Keychain")


def delete_password(cfg: Config) -> None:
    subprocess.run(
        [system.SECURITY, "delete-generic-password", "-s", cfg.keychain_service, "-a", cfg.vpn_username],
        capture_output=True,
        check=False,
    )
