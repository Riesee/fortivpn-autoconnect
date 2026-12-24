from pathlib import Path

from fortivpn_autoconnect import cli, config

from .conftest import set_platform

ROOT = Path(__file__).resolve().parent.parent


def test_env_example_is_valid():
    values = config.parse_env((ROOT / ".env.example").read_text())
    cfg = config.validate(values, ROOT / ".env.example")
    assert cfg.vpn_host == "vpn.example.com"
    assert cfg.otp_marker == "ACME OTP"


def test_env_example_has_no_password_key():
    assert "PASSWORD" not in (ROOT / ".env.example").read_text().replace("password", "")


def test_parser_has_all_commands():
    parser = cli.build_parser()
    for command in ("setup", "connect", "install", "uninstall", "restart", "status"):
        assert parser.parse_args([command]).command == command
    assert parser.parse_args(["menubar", "install"]).action == "install"


def test_refuses_to_run_on_unsupported_platforms(monkeypatch):
    set_platform(monkeypatch, "sunos5")
    assert cli.main(["status"]) == 2
