"""Configuration loaded from a ``.env`` file and strictly validated.

Every value that ends up on a command line, in the sudoers rule or in an HTTP
request is checked against a conservative allow-list pattern, so a malformed
or malicious config file cannot inject extra arguments or sudoers syntax.

The VPN password is deliberately *not* part of this file: it lives in the
macOS Keychain, the Windows Credential Manager or the Linux Secret Service
(GNOME Keyring / KWallet), see ``credentials.py``.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

ENV_VAR = "FORTIVPN_AUTOCONNECT_ENV"

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@+-]{1,64}$")
_CERT_RE = re.compile(r"^[0-9a-f]{64}$")
_SERVERCERT_RE = re.compile(r"^(?:pin-sha256:[A-Za-z0-9+/]{43}=|sha256:[0-9a-f]{64}|sha1:[0-9a-f]{40})$")
_PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_KEYCHAIN_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_POSIX_PATH_RE = re.compile(r"^/[A-Za-z0-9._/+-]+$")
_WINDOWS_PATH_RE = re.compile(r'^[A-Za-z]:\\[^"<>|?*\r\n]+$')
_RELAY_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~-]+)*/?$")
_RELAY_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_RELAY_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.-]{8,128}$")

OTP_SOURCES = ("messages", "relay")
DEFAULT_RELAY_URL = "https://ntfy.sh"

KNOWN_KEYS = {
    "VPN_HOST",
    "VPN_PORT",
    "VPN_USERNAME",
    "VPN_TRUSTED_CERT",
    "VPN_SERVERCERT",
    "OTP_SOURCE",
    "OTP_MARKER",
    "OTP_MIN_DIGITS",
    "OTP_MAX_DIGITS",
    "OTP_TIMEOUT",
    "RELAY_URL",
    "RELAY_TOPIC",
    "RELAY_TOKEN",
    "DOCKER_COMPOSE_PROJECT",
    "KEYCHAIN_SERVICE",
    "OPENFORTIVPN_PATH",
    "OPENCONNECT_PATH",
}


class ConfigError(ValueError):
    """The configuration file is missing or invalid."""


@dataclass(frozen=True)
class Config:
    vpn_host: str
    vpn_port: int
    vpn_username: str
    vpn_trusted_cert: str
    otp_marker: str
    otp_min_digits: int
    otp_max_digits: int
    otp_timeout: int
    docker_compose_project: str
    keychain_service: str
    openfortivpn_path: str
    source: Path
    otp_source: str = "messages"
    relay_url: str = DEFAULT_RELAY_URL
    relay_topic: str = ""
    relay_token: str = ""
    vpn_servercert: str = ""
    openconnect_path: str = ""

    @property
    def gateway(self) -> str:
        return f"{self.vpn_host}:{self.vpn_port}"

    @property
    def relay_topic_url(self) -> str:
        return f"{self.relay_url.rstrip('/')}/{self.relay_topic}"


def parse_env(text: str) -> dict[str, str]:
    """Minimal, dependency-free ``.env`` parser (no variable interpolation, no command substitution)."""
    values: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise ConfigError(f"line {lineno}: expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            value = re.sub(r"(?:^|\s+)#.*$", "", value)  # inline comment (also after an empty value)
        values[key] = value
    return values


def find_config_file(explicit: str | os.PathLike | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    elif os.environ.get(ENV_VAR):
        candidates.append(Path(os.environ[ENV_VAR]).expanduser())
    else:
        candidates += [Path.cwd() / ".env", paths.CONFIG_FILE]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    tried = ", ".join(str(p) for p in candidates)
    raise ConfigError(f"no configuration file found (looked in: {tried}). Copy .env.example to .env and edit it.")


def _int(values: dict[str, str], key: str, default: int, lo: int, hi: int) -> int:
    raw = values.get(key, "") or str(default)
    try:
        number = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be an integer") from None
    if not lo <= number <= hi:
        raise ConfigError(f"{key} must be between {lo} and {hi}")
    return number


def _optional(values: dict[str, str], key: str, pattern: re.Pattern[str], message: str) -> str:
    value = values.get(key, "")
    if value and not pattern.match(value):
        raise ConfigError(message)
    return value


def validate(values: dict[str, str], source: Path) -> Config:
    unknown = set(values) - KNOWN_KEYS
    if unknown:
        log.warning("Ignoring unknown configuration keys: %s", ", ".join(sorted(unknown)))

    host = values.get("VPN_HOST", "")
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        if not _HOST_RE.match(host):
            raise ConfigError("VPN_HOST must be a hostname or IPv4 address (no scheme, no port)") from None

    username = values.get("VPN_USERNAME", "")
    if not _USERNAME_RE.match(username):
        raise ConfigError("VPN_USERNAME is required and may contain only letters, digits and . _ @ + -")

    cert = values.get("VPN_TRUSTED_CERT", "").lower().replace(":", "")
    if cert and not _CERT_RE.match(cert):
        raise ConfigError("VPN_TRUSTED_CERT must be a 64-character SHA-256 hex digest")

    servercert = _optional(
        values,
        "VPN_SERVERCERT",
        _SERVERCERT_RE,
        "VPN_SERVERCERT must look like pin-sha256:<base64> (as printed by openconnect)",
    )

    marker = values.get("OTP_MARKER", "")
    if not marker or len(marker) > 64 or not marker.isprintable():
        raise ConfigError("OTP_MARKER is required: a short text that appears in your OTP SMS, e.g. 'OTP'")

    min_digits = _int(values, "OTP_MIN_DIGITS", 4, 4, 10)
    max_digits = _int(values, "OTP_MAX_DIGITS", 8, min_digits, 10)

    otp_source = values.get("OTP_SOURCE", "") or ("messages" if paths.IS_MACOS else "relay")
    if otp_source not in OTP_SOURCES:
        raise ConfigError(f"OTP_SOURCE must be one of: {', '.join(OTP_SOURCES)}")
    if otp_source == "messages" and not paths.IS_MACOS:
        raise ConfigError("OTP_SOURCE=messages is macOS-only; use OTP_SOURCE=relay on Windows and Linux")

    relay_url = values.get("RELAY_URL", "") or DEFAULT_RELAY_URL
    if not _RELAY_URL_RE.match(relay_url):
        raise ConfigError("RELAY_URL must be an https:// URL without credentials or query string")
    relay_topic = values.get("RELAY_TOPIC", "")
    if relay_topic and not _RELAY_TOPIC_RE.match(relay_topic):
        raise ConfigError(
            "RELAY_TOPIC must be 32-64 random characters (A-Z a-z 0-9 _ -). "
            "Generate one with: fortivpn-autoconnect relay setup"
        )
    if otp_source == "relay" and not relay_topic:
        raise ConfigError("RELAY_TOPIC is required with OTP_SOURCE=relay. Run: fortivpn-autoconnect relay setup")
    relay_token = _optional(values, "RELAY_TOKEN", _RELAY_TOKEN_RE, "RELAY_TOKEN contains invalid characters")

    project = _optional(
        values,
        "DOCKER_COMPOSE_PROJECT",
        _PROJECT_RE,
        "DOCKER_COMPOSE_PROJECT must be a valid Compose project name (lowercase, digits, - _)",
    )

    keychain_service = values.get("KEYCHAIN_SERVICE", "") or paths.APP_NAME
    if not _KEYCHAIN_RE.match(keychain_service):
        raise ConfigError("KEYCHAIN_SERVICE may contain only letters, digits and . _ -")

    openfortivpn = _optional(
        values,
        "OPENFORTIVPN_PATH",
        _POSIX_PATH_RE,
        "OPENFORTIVPN_PATH must be an absolute path without spaces or special characters",
    )
    openconnect = _optional(
        values,
        "OPENCONNECT_PATH",
        _WINDOWS_PATH_RE,
        "OPENCONNECT_PATH must be an absolute Windows path, e.g. C:\\msys64\\mingw64\\bin\\openconnect.exe",
    )

    return Config(
        vpn_host=host,
        vpn_port=_int(values, "VPN_PORT", 443, 1, 65535),
        vpn_username=username,
        vpn_trusted_cert=cert,
        otp_marker=marker,
        otp_min_digits=min_digits,
        otp_max_digits=max_digits,
        otp_timeout=_int(values, "OTP_TIMEOUT", 90, 30, 600),
        docker_compose_project=project,
        keychain_service=keychain_service,
        openfortivpn_path=openfortivpn,
        source=source,
        otp_source=otp_source,
        relay_url=relay_url,
        relay_topic=relay_topic,
        relay_token=relay_token,
        vpn_servercert=servercert,
        openconnect_path=openconnect,
    )


def check_permissions(path: Path) -> None:
    if paths.IS_WINDOWS:
        return  # %LOCALAPPDATA% and the project folder are protected by per-user ACLs
    mode = path.stat().st_mode
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        log.warning("%s is readable by other users; run: chmod 600 %s", path, path)


def load(explicit: str | os.PathLike | None = None) -> Config:
    path = find_config_file(explicit)
    check_permissions(path)
    return validate(parse_env(path.read_text(encoding="utf-8")), path)
