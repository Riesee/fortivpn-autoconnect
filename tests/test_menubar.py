from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from fortivpn_autoconnect import menubar, paths

from .conftest import posix_only

pytestmark = posix_only


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    """Render the plugin and provide a fake `launchctl` that reports the service as loaded."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "launchctl"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    script = tmp_path / "plugin.py"
    script.write_text(menubar.render_plugin(sys.executable, launchctl=str(fake)))
    script.chmod(0o755)

    def render(state: dict, pid: int | None = None) -> str:
        paths.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        paths.STATE_FILE.write_text(json.dumps(dict(state, pid=pid or os.getpid())))
        return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=True).stdout

    return render


def test_connected(plugin):
    out = plugin({"state": "connected", "ip": "10.0.0.2", "since": time.time() - 3900})
    assert out.splitlines()[0] == "VPN | sfimage=lock.shield.fill"
    assert "FortiVPN: Connected" in out
    assert "IP: 10.0.0.2" in out
    assert "Connected for 1h 05m" in out
    assert "Reconnect | bash=" in out


def test_retry_shows_sanitised_error(plugin):
    out = plugin({"state": "retry", "retry_in": 42, "last_error": "boom | bash=/bin/rm param1=-rf\nsecond line"})
    error_line = next(line for line in out.splitlines() if line.startswith("Last error"))
    assert error_line == "Last error: boom / bash=/bin/rm param1=-rf second line | color=red"
    assert "Next attempt in ~42s" in out


def test_idle_names_project(plugin):
    assert "Idle (demo not running)" in plugin({"state": "idle", "project": "demo"})


def test_dead_pid_means_service_not_running(plugin):
    out = plugin({"state": "connected"}, pid=2**22 + 12345)  # a PID that cannot exist
    assert "FortiVPN: Service not running" in out


def test_render_refuses_paths_with_spaces(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "STATE_FILE", tmp_path / "with space" / "state.json")
    with pytest.raises(ValueError):
        menubar.render_plugin("/usr/bin/python3")
