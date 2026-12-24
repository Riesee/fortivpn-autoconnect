"""Well-known file locations. None of them contain spaces (SwiftBar and sudoers rely on that)."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "fortivpn-autoconnect"
SERVICE_LABEL = "io.github.fortivpn-autoconnect"

HOME = Path.home()
CONFIG_DIR = HOME / ".config" / APP_NAME
CONFIG_FILE = CONFIG_DIR / ".env"
STATE_DIR = HOME / ".local" / "state" / APP_NAME
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / "lock"
MESSAGES_OK_MARKER = STATE_DIR / "messages_access_ok"
MENUBAR_DIR = HOME / ".local" / "share" / APP_NAME / "menubar"
LOG_FILE = HOME / "Library" / "Logs" / f"{APP_NAME}.log"
PLIST_FILE = HOME / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"
MESSAGES_DB = HOME / "Library" / "Messages" / "chat.db"
SUDOERS_FILE = Path("/etc/sudoers.d") / APP_NAME


def ensure_private_dir(path: Path) -> Path:
    """Create a directory readable only by the current user."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path
