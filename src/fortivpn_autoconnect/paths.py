"""Well-known file locations for each platform.

On macOS none of the paths contain spaces (SwiftBar and sudoers rely on that).
On Windows everything lives under %LOCALAPPDATA%, which is private to the user.
On Linux the XDG base directories are used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "fortivpn-autoconnect"
SERVICE_LABEL = "io.github.fortivpn-autoconnect"  # launchd label (macOS)
TASK_NAME = APP_NAME  # Task Scheduler name (Windows)

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

HOME = Path.home()

if IS_WINDOWS:
    _BASE = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / APP_NAME
    CONFIG_DIR = _BASE
    STATE_DIR = _BASE / "state"
    LOG_FILE = _BASE / "logs" / f"{APP_NAME}.log"
    MENUBAR_DIR = _BASE / "tray"
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / APP_NAME
    STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local" / "state") / APP_NAME
    if IS_MACOS:
        CONFIG_DIR = HOME / ".config" / APP_NAME
        STATE_DIR = HOME / ".local" / "state" / APP_NAME
    LOG_FILE = HOME / "Library" / "Logs" / f"{APP_NAME}.log" if IS_MACOS else STATE_DIR / f"{APP_NAME}.log"
    MENUBAR_DIR = HOME / ".local" / "share" / APP_NAME / "menubar"

CONFIG_FILE = CONFIG_DIR / ".env"
STATE_FILE = STATE_DIR / "state.json"
CONTROL_FILE = STATE_DIR / "control.json"
LOCK_FILE = STATE_DIR / "lock"
MESSAGES_OK_MARKER = STATE_DIR / "messages_access_ok"
PLIST_FILE = HOME / "Library" / "LaunchAgents" / f"{SERVICE_LABEL}.plist"
MESSAGES_DB = HOME / "Library" / "Messages" / "chat.db"
SUDOERS_FILE = Path("/etc/sudoers.d") / APP_NAME
SYSTEMD_UNIT = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "systemd" / "user" / f"{APP_NAME}.service"


def ensure_private_dir(path: Path) -> Path:
    """Create a directory readable only by the current user (on Windows, %LOCALAPPDATA% is already private)."""
    path.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        os.chmod(path, 0o700)
    return path
