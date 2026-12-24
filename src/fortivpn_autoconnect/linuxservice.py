"""Running in the background on Linux as a systemd *user* service.

The service runs as your user (not root) and starts when you log in. Root is
only used for openfortivpn itself, through the same pinned sudo rule as on
macOS.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import paths, system
from .config import Config


class LinuxServiceError(RuntimeError):
    pass


def _quote(arg: str) -> str:
    """Quote one ExecStart argument for systemd: escape specifiers (%), backslashes and quotes."""
    if any(ch in arg for ch in "\r\n"):
        raise LinuxServiceError(f"unsupported character in path: {arg!r}")
    escaped = arg.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def unit_file(config_file: Path, python: str | None = None) -> str:
    python = python or sys.executable
    args = [python, "-m", "fortivpn_autoconnect", "--config", str(config_file), "run", "--service"]
    return (
        "[Unit]\n"
        "Description=FortiGate SSL-VPN autoconnect (fortivpn-autoconnect)\n"
        "After=network-online.target graphical-session.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        f"ExecStart={' '.join(_quote(a) for a in args)}\n"
        "Restart=always\n"
        "RestartSec=30\n"
        "KillSignal=SIGTERM\n"
        "TimeoutStopSec=20\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _systemctl(*args: str, check: bool = True):
    result = system.run([system.SYSTEMCTL, "--user", *args], timeout=60)
    if check and result.returncode != 0:
        raise LinuxServiceError((result.stderr or result.stdout).strip() or f"systemctl --user {args[0]} failed")
    return result


def install(cfg: Config) -> None:
    from .service import install_config  # shared: copies .env to the private config directory

    config_file = install_config(cfg)
    paths.ensure_private_dir(paths.STATE_DIR)
    unit = paths.SYSTEMD_UNIT
    unit.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(unit, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(unit_file(config_file))
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", unit.name)
    _systemctl("restart", unit.name)  # pick up a changed unit or configuration


def uninstall() -> None:
    _systemctl("disable", "--now", paths.SYSTEMD_UNIT.name, check=False)
    paths.SYSTEMD_UNIT.unlink(missing_ok=True)
    _systemctl("daemon-reload", check=False)


def is_running() -> bool:
    return _systemctl("is-active", "--quiet", paths.SYSTEMD_UNIT.name, check=False).returncode == 0


def restart() -> None:
    if not paths.SYSTEMD_UNIT.exists():
        raise LinuxServiceError("The service is not installed. Run: fortivpn-autoconnect install")
    _systemctl("restart", paths.SYSTEMD_UNIT.name)
