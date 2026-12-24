import os

import pytest

from fortivpn_autoconnect import config

from .conftest import VALID_ENV, posix_only


def test_parse_env_handles_comments_quotes_and_export():
    text = """
    # comment
    export VPN_HOST=vpn.example.com
    VPN_USERNAME="jdoe"
    OTP_MARKER='ACME OTP'
    VPN_PORT=8443   # inline comment
    """
    values = config.parse_env(text)
    assert values == {
        "VPN_HOST": "vpn.example.com",
        "VPN_USERNAME": "jdoe",
        "OTP_MARKER": "ACME OTP",
        "VPN_PORT": "8443",
    }


def test_parse_env_empty_value_with_comment():
    values = config.parse_env("VPN_TRUSTED_CERT=           # explanation\nOTP_MARKER=A#B")
    assert values["VPN_TRUSTED_CERT"] == ""
    assert values["OTP_MARKER"] == "A#B"


def test_parse_env_does_not_expand_or_execute():
    values = config.parse_env("VPN_USERNAME=$(whoami)\nOTP_MARKER=${HOME}")
    assert values["VPN_USERNAME"] == "$(whoami)"
    assert values["OTP_MARKER"] == "${HOME}"


def test_parse_env_rejects_garbage():
    with pytest.raises(config.ConfigError):
        config.parse_env("this is not a key value pair")


def test_valid_config(cfg):
    assert cfg.gateway == "vpn.example.com:443"
    assert cfg.otp_min_digits == 4 and cfg.otp_max_digits == 8
    assert cfg.keychain_service == "fortivpn-autoconnect"


@pytest.mark.parametrize(
    "key,value",
    [
        ("VPN_HOST", "vpn.example.com;rm -rf /"),
        ("VPN_HOST", "vpn.example.com:443"),
        ("VPN_HOST", "https://vpn.example.com"),
        ("VPN_HOST", "vpn.example.com --pppd-plugin=/tmp/x.so"),
        ("VPN_HOST", ""),
        ("VPN_USERNAME", "j doe"),
        ("VPN_USERNAME", "jdoe,ALL"),
        ("VPN_USERNAME", "jdoe\nroot ALL=(ALL) NOPASSWD: ALL"),
        ("VPN_USERNAME", ""),
        ("VPN_PORT", "0"),
        ("VPN_PORT", "70000"),
        ("VPN_PORT", "443 -c /tmp/evil"),
        ("VPN_TRUSTED_CERT", "abc"),
        ("VPN_TRUSTED_CERT", "g" * 64),
        ("OTP_MARKER", ""),
        ("OTP_MARKER", "x" * 65),
        ("OTP_MIN_DIGITS", "2"),
        ("DOCKER_COMPOSE_PROJECT", "My Project"),
        ("KEYCHAIN_SERVICE", "svc;evil"),
        ("OPENFORTIVPN_PATH", "relative/openfortivpn"),
        ("OPENFORTIVPN_PATH", "/opt/my tools/openfortivpn"),
    ],
)
def test_rejects_unsafe_values(tmp_path, key, value):
    values = dict(VALID_ENV, **{key: value})
    with pytest.raises(config.ConfigError):
        config.validate(values, tmp_path / ".env")


def test_trusted_cert_is_normalised(tmp_path):
    digest = "AB:" * 31 + "CD"
    digest = digest.replace(":", "")  # 64 hex chars, upper case
    cfg = config.validate(dict(VALID_ENV, VPN_TRUSTED_CERT=digest), tmp_path / ".env")
    assert cfg.vpn_trusted_cert == digest.lower()


def test_ipv4_host_is_accepted(tmp_path):
    cfg = config.validate(dict(VALID_ENV, VPN_HOST="203.0.113.10"), tmp_path / ".env")
    assert cfg.vpn_host == "203.0.113.10"


@posix_only
def test_load_warns_about_world_readable_file(tmp_path, caplog):
    env = tmp_path / ".env"
    env.write_text("\n".join(f"{k}={v}" for k, v in VALID_ENV.items()))
    os.chmod(env, 0o644)
    config.load(env)
    assert "readable by other users" in caplog.text


def test_missing_config_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(config.ENV_VAR, raising=False)
    with pytest.raises(config.ConfigError):
        config.load()


def test_relay_settings(tmp_path):
    topic = "a" * 43
    cfg = config.validate(dict(VALID_ENV, OTP_SOURCE="relay", RELAY_TOPIC=topic), tmp_path / ".env")
    assert cfg.relay_topic_url == f"https://ntfy.sh/{topic}"
    cfg = config.validate(
        dict(VALID_ENV, OTP_SOURCE="relay", RELAY_TOPIC=topic, RELAY_URL="https://ntfy.example.com/"),
        tmp_path / ".env",
    )
    assert cfg.relay_topic_url == f"https://ntfy.example.com/{topic}"


@pytest.mark.parametrize(
    "key,value",
    [
        ("OTP_SOURCE", "carrier-pigeon"),
        ("RELAY_URL", "http://ntfy.sh"),
        ("RELAY_URL", "https://user:pass@ntfy.sh"),
        ("RELAY_URL", "https://ntfy.sh/?x=1"),
        ("RELAY_URL", "file:///etc/passwd"),
        ("RELAY_TOPIC", "short"),
        ("RELAY_TOPIC", "a" * 40 + "/../x"),
        ("RELAY_TOKEN", "bad token"),
        ("VPN_SERVERCERT", "yes"),
        ("OPENCONNECT_PATH", "openconnect.exe"),
    ],
)
def test_rejects_unsafe_relay_and_windows_values(tmp_path, key, value):
    values = dict(VALID_ENV, OTP_SOURCE="relay", RELAY_TOPIC="a" * 43)
    values[key] = value
    with pytest.raises(config.ConfigError):
        config.validate(values, tmp_path / ".env")


def test_relay_requires_topic(tmp_path):
    with pytest.raises(config.ConfigError, match="RELAY_TOPIC is required"):
        config.validate(dict(VALID_ENV, OTP_SOURCE="relay"), tmp_path / ".env")
