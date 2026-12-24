"""Running in the background as a per-user launchd agent."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import paths, system
from .config import Config

PROTECTED_DIRS = ("Desktop", "Documents", "Downloads")  # launchd agents cannot read these (TCC)


class ServiceError(RuntimeError):
    pass


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _target() -> str:
    return f"{_domain()}/{paths.SERVICE_LABEL}"


def is_loaded() -> bool:
    return system.run([system.LAUNCHCTL, "print", _target()], timeout=10).returncode == 0


def _check_package_location() -> None:
    probe = subprocess.run(
        [sys.executable, "-c", "import fortivpn_autoconnect, sys; sys.stdout.write(fortivpn_autoconnect.__file__)"],
        capture_output=True,
        text=True,
        cwd="/",
        check=False,
    )
    if probe.returncode != 0:
        raise ServiceError(
            "The package is not installed for this Python. From the project folder run:\n"
            f"  {sys.executable} -m pip install --user ."
        )
    location = Path(probe.stdout).resolve()
    for name in PROTECTED_DIRS:
        protected = Path.home() / name
        if protected in location.parents:
            raise ServiceError(
                f"The package is installed from ~/{name}, which background services cannot read.\n"
                f"Reinstall without -e:  {sys.executable} -m pip install --user ."
            )


def install_config(cfg: Config) -> Path:
    """Copy the active .env to a private, stable location the agent reads from."""
    paths.ensure_private_dir(paths.CONFIG_DIR)
    if cfg.source.resolve() != paths.CONFIG_FILE.resolve():
        shutil.copyfile(cfg.source, paths.CONFIG_FILE)
    os.chmod(paths.CONFIG_FILE, 0o600)
    return paths.CONFIG_FILE


def install(cfg: Config) -> None:
    _check_package_location()
    config_file = install_config(cfg)

    paths.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(paths.LOG_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.close(fd)
    os.chmod(paths.LOG_FILE, 0o600)

    plist = {
        "Label": paths.SERVICE_LABEL,
        "ProgramArguments": [
            sys.executable,
            "-m",
            "fortivpn_autoconnect",
            "--config",
            str(config_file),
            "run",
            "--service",
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "ProcessType": "Background",
        "WorkingDirectory": "/",
        "StandardOutPath": str(paths.LOG_FILE),
        "StandardErrorPath": str(paths.LOG_FILE),
        "EnvironmentVariables": {
            "PATH": "/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:"
            "/usr/bin:/bin:/usr/sbin:/sbin",
            "PYTHONUNBUFFERED": "1",
        },
    }
    paths.PLIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(paths.PLIST_FILE, "wb") as fh:
        plistlib.dump(plist, fh)
    os.chmod(paths.PLIST_FILE, 0o644)

    system.run([system.LAUNCHCTL, "bootout", _target()], timeout=30)
    time.sleep(1)
    result = system.run([system.LAUNCHCTL, "bootstrap", _domain(), str(paths.PLIST_FILE)], timeout=30)
    if result.returncode != 0:
        raise ServiceError(f"launchctl bootstrap failed: {result.stderr.strip()}")


def uninstall() -> None:
    system.run([system.LAUNCHCTL, "bootout", _target()], timeout=30)
    paths.PLIST_FILE.unlink(missing_ok=True)


def restart() -> None:
    if system.run([system.LAUNCHCTL, "kickstart", "-k", _target()], timeout=30).returncode == 0:
        return
    if not paths.PLIST_FILE.exists():
        raise ServiceError("The service is not installed. Run: fortivpn-autoconnect install")
    result = system.run([system.LAUNCHCTL, "bootstrap", _domain(), str(paths.PLIST_FILE)], timeout=30)
    if result.returncode != 0:
        raise ServiceError(f"launchctl bootstrap failed: {result.stderr.strip()}")


def tail_log(lines: int = 10) -> str:
    try:
        return "".join(paths.LOG_FILE.read_text(errors="ignore").splitlines(keepends=True)[-lines:])
    except OSError:
        return ""
