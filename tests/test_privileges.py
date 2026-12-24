import os

from fortivpn_autoconnect import config, privileges

from .conftest import VALID_ENV, posix_only

BIN = "/opt/homebrew/bin/openfortivpn"
CERT = "ab" * 32


def test_command_is_pinned_and_ignores_default_config(cfg):
    assert privileges.openfortivpn_command(cfg, BIN) == [BIN, "-c", "/dev/null", "vpn.example.com:443", "-u", "jdoe"]


def test_command_with_trusted_cert(tmp_path):
    cfg = config.validate(dict(VALID_ENV, VPN_TRUSTED_CERT=CERT), tmp_path / ".env")
    assert privileges.openfortivpn_command(cfg, BIN)[-2:] == ["--trusted-cert", CERT]


def test_sudoers_rule_escapes_colon_and_has_no_wildcards(cfg):
    rule = privileges.sudoers_rule(cfg, BIN, user="alice")
    assert rule == f"alice ALL=(root) NOPASSWD: {BIN} -c /dev/null vpn.example.com\\:443 -u jdoe"
    assert "*" not in rule and "ALL=(ALL)" not in rule


def test_rule_check_uses_exact_command(cfg, monkeypatch):
    seen = {}

    def fake_run(args, timeout=30, **kw):
        seen["args"] = args

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(privileges.system, "run", fake_run)
    assert privileges.rule_active(cfg, BIN)
    assert seen["args"] == ["/usr/bin/sudo", "-n", "-l", *privileges.openfortivpn_command(cfg, BIN)]


@posix_only
def test_audit_flags_user_owned_binary(tmp_path):
    binary = tmp_path / "openfortivpn"
    binary.write_text("#!/bin/sh\n")
    os.chmod(binary, 0o755)
    findings = privileges.audit_binary(str(binary))
    if os.getuid() != 0:
        assert str(binary) in findings
