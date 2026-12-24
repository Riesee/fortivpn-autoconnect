"""Configuration loaded from a ``.env`` file and strictly validated.

Every value that ends up on a command line or in the sudoers rule is checked
against a conservative allow-list pattern, so a malformed or malicious config
file cannot inject extra arguments or sudoers syntax.

The VPN password is deliberately *not* part of this file: it lives in the
macOS Keychain (see ``keychain.py``).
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
_PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_KEYCHAIN_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PATH_RE = re.compile(r"^/[A-Za-z0-9._/+-]+$")

KNOWN_KEYS = {
    "VPN_HOST",
    "VPN_PORT",
    "VPN_USERNAME",
    "VPN_TRUSTED_CERT",
    "OTP_MARKER",
    "OTP_MIN_DIGITS",
    "OTP_MAX_DIGITS",
    "OTP_TIMEOUT",
    "DOCKER_COMPOSE_PROJECT",
    "KEYCHAIN_SERVICE",
    "OPENFORTIVPN_PATH",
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

    @property
    def gateway(self) -> str:
        return f"{self.vpn_host}:{self.vpn_port}"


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
            value = re.sub(r"\s+#.*$", "", value)  # inline comment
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

    marker = values.get("OTP_MARKER", "")
    if not marker or len(marker) > 64 or not marker.isprintable():
        raise ConfigError("OTP_MARKER is required: a short text that appears in your OTP SMS, e.g. 'OTP'")

    min_digits = _int(values, "OTP_MIN_DIGITS", 4, 4, 10)
    max_digits = _int(values, "OTP_MAX_DIGITS", 8, min_digits, 10)

    project = values.get("DOCKER_COMPOSE_PROJECT", "")
    if project and not _PROJECT_RE.match(project):
        raise ConfigError("DOCKER_COMPOSE_PROJECT must be a valid Compose project name (lowercase, digits, - _)")

    keychain_service = values.get("KEYCHAIN_SERVICE", "") or paths.APP_NAME
    if not _KEYCHAIN_RE.match(keychain_service):
        raise ConfigError("KEYCHAIN_SERVICE may contain only letters, digits and . _ -")

    binary = values.get("OPENFORTIVPN_PATH", "")
    if binary and not _PATH_RE.match(binary):
        raise ConfigError("OPENFORTIVPN_PATH must be an absolute path without spaces or special characters")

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
        openfortivpn_path=binary,
        source=source,
    )


def check_permissions(path: Path) -> None:
    mode = path.stat().st_mode
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        log.warning("%s is readable by other users; run: chmod 600 %s", path, path)


def load(explicit: str | os.PathLike | None = None) -> Config:
    path = find_config_file(explicit)
    check_permissions(path)
    return validate(parse_env(path.read_text(encoding="utf-8")), path)
