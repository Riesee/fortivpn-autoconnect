"""The Windows backend, driven against a fake openconnect (runs on every OS)."""

import sys
from pathlib import Path

import pytest

from fortivpn_autoconnect import config, system, tunnel

from .conftest import VALID_ENV

FAKE = str(Path(__file__).parent / "fakes" / "fake_openconnect.py")
PASSWORD = "s3cret pass"


class FakeOtp:
    def __init__(self, code="482913"):
        self.code = code
        self.prepared = False

    def prepare(self):
        self.prepared = True

    def wait(self, timeout):
        assert self.prepared, "prepare() must run before the password is sent"
        return self.code


@pytest.fixture
def run_scenario(tmp_path, monkeypatch):
    record = tmp_path / "record.txt"
    monkeypatch.setattr(system, "is_admin", lambda: True)
    monkeypatch.setattr(system, "find_openconnect", lambda configured="": "openconnect")
    monkeypatch.setattr(system, "notify", lambda *a, **k: None)
    cfg = config.validate(dict(VALID_ENV), tmp_path / ".env")

    original = tunnel.openconnect_command

    def run(scenario, otp=None):
        def command(cfg, binary):
            return [sys.executable, FAKE, scenario, str(record), *original(cfg, binary)[1:]]

        monkeypatch.setattr(tunnel, "openconnect_command", command)
        child = tunnel._start_openconnect(cfg, PASSWORD, otp or FakeOtp(), verbose=False)
        return child, record

    return run


def _record(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


def test_successful_login_types_password_and_code(run_scenario):
    child, record = run_scenario("ok")
    try:
        assert child.isalive()
        assert child.ip == "10.9.8.7"
        data = _record(record)
        assert data["password"] == PASSWORD
        assert data["code"] == "482913"
        assert PASSWORD not in data["argv"]  # never on the command line
        assert "--protocol=fortinet" in data["argv"]
    finally:
        tunnel.stop(child)
    assert not child.isalive()


def test_untrusted_certificate_is_rejected(run_scenario):
    with pytest.raises(tunnel.FatalError, match="VPN_SERVERCERT=pin-sha256:"):
        run_scenario("cert")


def test_cert_prompt_is_answered_no(run_scenario, tmp_path):
    with pytest.raises(tunnel.FatalError):
        run_scenario("cert")
    assert (tmp_path / "record.txt").read_text() == "answer=no"


def test_wrong_password(run_scenario):
    with pytest.raises(tunnel.FatalError, match="Authentication failed"):
        run_scenario("badpass")


def test_rejected_code_is_fatal(run_scenario):
    with pytest.raises(tunnel.FatalError, match="Authentication failed"):
        run_scenario("badotp")


def test_missing_sms_is_transient(run_scenario):
    with pytest.raises(tunnel.TransientError, match="no SMS code"):
        run_scenario("ok", otp=FakeOtp(code=None))


def test_requires_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "is_admin", lambda: False)
    cfg = config.validate(dict(VALID_ENV), tmp_path / ".env")
    with pytest.raises(tunnel.FatalError, match="administrator"):
        tunnel._start_openconnect(cfg, PASSWORD, FakeOtp(), verbose=False)


def test_openconnect_command_pins_servercert(tmp_path):
    pin = "pin-sha256:" + "B" * 43 + "="
    cfg = config.validate(dict(VALID_ENV, VPN_SERVERCERT=pin), tmp_path / ".env")
    assert tunnel.openconnect_command(cfg, "oc.exe") == [
        "oc.exe",
        "--protocol=fortinet",
        "--user",
        "jdoe",
        "--servercert",
        pin,
        "vpn.example.com:443",
    ]
