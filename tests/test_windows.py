"""Windows-specific pieces that can be verified on any OS."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from fortivpn_autoconnect import config, paths, system, tray, winservice

from .conftest import VALID_ENV

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_task_xml_is_well_formed_and_escaped():
    xml = winservice.task_xml(Path(r"C:\Users\A&B <x>\fva\.env"), python=r"C:\Py\pythonw.exe", user="CORP\\a&b")
    root = ET.fromstring(xml.replace('encoding="UTF-16"', ""))
    principal = root.find("t:Principals/t:Principal", NS)
    assert principal.find("t:RunLevel", NS).text == "HighestAvailable"
    assert principal.find("t:UserId", NS).text == "CORP\\a&b"
    exec_ = root.find("t:Actions/t:Exec", NS)
    assert exec_.find("t:Command", NS).text == r"C:\Py\pythonw.exe"
    assert exec_.find("t:Arguments", NS).text == (
        r'-m fortivpn_autoconnect --config "C:\Users\A&B <x>\fva\.env" run --service'
    )
    assert root.find("t:Settings/t:ExecutionTimeLimit", NS).text == "PT0S"


def test_windows_notification_never_puts_text_in_the_script(monkeypatch):
    calls = []
    monkeypatch.setattr(paths, "IS_WINDOWS", True)
    monkeypatch.setattr(system, "run", lambda args, timeout=30, **kw: calls.append((args, kw)))
    evil = "'); Remove-Item C:\\ -Recurse; ('"
    system.notify(evil)
    args, kwargs = calls[0]
    assert all(evil not in a for a in args)
    assert kwargs["env"]["FVA_MESSAGE"] == evil


def test_messages_source_is_rejected_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "IS_WINDOWS", True)
    with pytest.raises(config.ConfigError, match="macOS-only"):
        config.validate(dict(VALID_ENV, OTP_SOURCE="messages"), tmp_path / ".env")
    with pytest.raises(config.ConfigError, match="RELAY_TOPIC is required"):
        config.validate(dict(VALID_ENV), tmp_path / ".env")  # relay is the default on Windows


def test_control_requests_roundtrip(isolated_paths):
    assert system.take_request() is None
    system.request("reconnect")
    assert system.take_request() == "reconnect"
    assert system.take_request() is None
    with pytest.raises(ValueError):
        system.request("rm -rf")


def test_stale_or_bogus_control_requests_are_ignored(isolated_paths):
    paths.STATE_DIR.mkdir(parents=True)
    paths.CONTROL_FILE.write_text('{"action": "reconnect", "time": 0}')
    assert system.take_request() is None
    paths.CONTROL_FILE.write_text('{"action": "format c:", "time": 9999999999}')
    assert system.take_request() is None


def test_tray_description():
    lines = tray.describe("connected", {"ip": "10.0.0.2", "since": 0})
    assert lines[0] == "FortiVPN: Connected" and lines[1] == "IP: 10.0.0.2"
    assert tray.describe("idle", {"project": "demo"})[0] == "FortiVPN: Idle (demo not running)"
    assert "Last error: boom" in tray.describe("retry", {"last_error": "boom"})
