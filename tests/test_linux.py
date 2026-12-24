"""Linux-specific pieces (systemd unit, notifications, tunnel address), verified on any OS."""

import pytest

from fortivpn_autoconnect import config, linuxservice, paths, system

from .conftest import VALID_ENV, set_platform


def test_unit_file_quotes_and_escapes_arguments(tmp_path):
    unit = linuxservice.unit_file(tmp_path / 'my "100%" dir' / ".env", python="/home/a b/.venv/bin/python")
    exec_start = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    assert exec_start.startswith('ExecStart="/home/a b/.venv/bin/python" "-m" "fortivpn_autoconnect" "--config" ')
    assert '\\"100%%\\"' in exec_start  # quotes escaped, systemd specifier escaped
    assert exec_start.endswith('"run" "--service"')
    assert "Restart=always" in unit and "WantedBy=default.target" in unit


def test_unit_file_rejects_newlines(tmp_path):
    with pytest.raises(linuxservice.LinuxServiceError):
        linuxservice.unit_file(tmp_path / "evil\nExecStartPre=/bin/sh" / ".env", python="/usr/bin/python3")


def test_install_writes_unit_and_enables_it(cfg, monkeypatch, tmp_path):
    calls = []

    class Result:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(system, "run", lambda args, timeout=30, **kw: (calls.append(args), Result())[1])
    cfg_file = tmp_path / ".env"
    cfg_file.write_text("VPN_HOST=vpn.example.com\n")
    linuxservice.install(config.validate(dict(VALID_ENV), cfg_file))
    assert paths.SYSTEMD_UNIT.exists()
    assert [c[2:] for c in calls][:2] == [["daemon-reload"], ["enable", "--now", paths.SYSTEMD_UNIT.name]]
    assert all(c[1] == "--user" for c in calls)  # never a system-wide (root) unit


def test_linux_notification_passes_text_as_arguments(monkeypatch):
    calls = []
    set_platform(monkeypatch, "linux")
    monkeypatch.setattr(system.os.path, "exists", lambda p: True)
    monkeypatch.setattr(system, "run", lambda args, timeout=30, **kw: calls.append(args))
    system.notify("--icon=/etc/passwd $(reboot)")
    args = calls[0]
    assert args[0] == system.NOTIFY_SEND
    assert args[args.index("--") + 2] == "--icon=/etc/passwd $(reboot)"  # after "--": never parsed as an option


def test_linux_tunnel_ip(monkeypatch):
    set_platform(monkeypatch, "linux")
    monkeypatch.setattr(system.os.path, "exists", lambda p: p == "/usr/sbin/ip")

    class Result:
        stdout = "5: ppp0    inet 10.211.4.7 peer 192.0.2.1/32 scope global ppp0\\       valid_lft forever"

    monkeypatch.setattr(system, "run", lambda args, timeout=30, **kw: Result())
    assert system.tunnel_ip() == "10.211.4.7"


def test_linux_defaults_to_relay(monkeypatch, tmp_path):
    set_platform(monkeypatch, "linux")
    with pytest.raises(config.ConfigError, match="RELAY_TOPIC is required"):
        config.validate(dict(VALID_ENV), tmp_path / ".env")
    with pytest.raises(config.ConfigError, match="macOS-only"):
        config.validate(dict(VALID_ENV, OTP_SOURCE="messages"), tmp_path / ".env")
    cfg = config.validate(dict(VALID_ENV, RELAY_TOPIC="x" * 43), tmp_path / ".env")
    assert cfg.otp_source == "relay"
