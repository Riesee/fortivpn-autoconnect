import sqlite3
import sys
from pathlib import Path

import pytest

from fortivpn_autoconnect import config, menubar, paths


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    """Point every well-known location into a temporary directory."""
    home = tmp_path / "home"
    for name, rel in {
        "CONFIG_DIR": ".config/fva",
        "CONFIG_FILE": ".config/fva/.env",
        "STATE_DIR": ".local/state/fva",
        "STATE_FILE": ".local/state/fva/state.json",
        "CONTROL_FILE": ".local/state/fva/control.json",
        "LOCK_FILE": ".local/state/fva/lock",
        "MESSAGES_OK_MARKER": ".local/state/fva/messages_access_ok",
        "MENUBAR_DIR": ".local/share/fva/menubar",
        "LOG_FILE": "Library/Logs/fva.log",
        "PLIST_FILE": "Library/LaunchAgents/fva.plist",
        "MESSAGES_DB": "Library/Messages/chat.db",
    }.items():
        monkeypatch.setattr(paths, name, home / rel)
    monkeypatch.setattr(menubar, "_PLUGIN_POINTER", home / ".local/state/fva/menubar_plugin_path")
    monkeypatch.setattr(paths, "SYSTEMD_UNIT", home / ".config/systemd/user/fva.service")
    return home


@pytest.fixture(autouse=True)
def as_macos(monkeypatch):
    """Platform-dependent defaults behave like macOS unless a test switches the platform explicitly."""
    set_platform(monkeypatch, "darwin")


def set_platform(monkeypatch, name: str) -> None:
    monkeypatch.setattr(paths, "IS_MACOS", name == "darwin")
    monkeypatch.setattr(paths, "IS_WINDOWS", name == "win32")
    monkeypatch.setattr(paths, "IS_LINUX", name == "linux")


VALID_ENV = {
    "VPN_HOST": "vpn.example.com",
    "VPN_PORT": "443",
    "VPN_USERNAME": "jdoe",
    "OTP_MARKER": "ACME OTP",
}


@pytest.fixture
def cfg(tmp_path):
    return config.validate(dict(VALID_ENV), tmp_path / ".env")


@pytest.fixture
def messages_db(tmp_path) -> Path:
    db = tmp_path / "chat.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT, attributedBody BLOB, "
        "date INTEGER, is_from_me INTEGER)"
    )
    con.commit()
    con.close()
    return db


def add_message(db: Path, text=None, body=None, from_me=0):
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO message (text, attributedBody, date, is_from_me) VALUES (?, ?, 0, ?)", (text, body, from_me)
    )
    con.commit()
    con.close()


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX-specific behaviour")
