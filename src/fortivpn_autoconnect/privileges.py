"""Least-privilege sudo rule for openfortivpn (macOS and Linux).

openfortivpn must run as root to create the PPP interface and routes. Instead
of allowing ``openfortivpn`` with *any* arguments (which would let any process
running as you pass ``--pppd-plugin``, ``--pppd-log`` or ``-c`` and gain root),
the rule pins the exact command line this tool uses:

    <user> ALL=(root) NOPASSWD: /path/openfortivpn -c /dev/null host\\:port -u user [--trusted-cert sha256]

``-c /dev/null`` stops openfortivpn from loading its default configuration
file (in a Homebrew installation it is writable without root).
"""

from __future__ import annotations

import logging
import os
import stat
import subprocess
import tempfile
from pathlib import Path

from . import paths, system
from .config import Config

log = logging.getLogger(__name__)


def openfortivpn_command(cfg: Config, binary: str) -> list[str]:
    """The one and only command line that will ever be run as root."""
    cmd = [binary, "-c", "/dev/null", cfg.gateway, "-u", cfg.vpn_username]
    if cfg.vpn_trusted_cert:
        cmd += ["--trusted-cert", cfg.vpn_trusted_cert]
    return cmd


def _sudoers_escape(arg: str) -> str:
    # Characters with special meaning inside a sudoers Cmnd specification.
    for ch in ("\\", ",", ":", "=", " "):
        arg = arg.replace(ch, "\\" + ch)
    return arg


def sudoers_rule(cfg: Config, binary: str, user: str | None = None) -> str:
    user = user or system.current_user()
    return f"{user} ALL=(root) NOPASSWD: " + " ".join(_sudoers_escape(a) for a in openfortivpn_command(cfg, binary))


def rule_active(cfg: Config, binary: str) -> bool:
    """True if sudo would run our exact command without asking for a password."""
    result = system.run([system.SUDO, "-n", "-l", *openfortivpn_command(cfg, binary)], timeout=15)
    return result.returncode == 0


def install_rule(cfg: Config, binary: str) -> None:
    """Install the rule root-owned with mode 0440.

    Root first copies the staged file into a root-owned temporary file and
    validates *that* copy, so nothing running as the user can swap the content
    between validation and installation. Files in sudoers.d whose name contains
    a dot are ignored by sudo, so the temporary file is never active.
    """
    content = (
        f"# Managed by {paths.APP_NAME}. Allows exactly one openfortivpn command line.\n{sudoers_rule(cfg, binary)}\n"
    )
    script = (
        'set -e; umask 077; tmp=$(mktemp "$3/.fva.XXXXXX"); trap \'rm -f "$tmp"\' EXIT; '
        'cat "$1" > "$tmp"; chmod 0440 "$tmp"; "$4" -cf "$tmp" >/dev/null; '
        '"$5" -m 0440 -o root -g "$6" "$tmp" "$2"'
    )
    with tempfile.TemporaryDirectory(prefix="fva-") as tmpdir:  # private 0700 dir
        staged = Path(tmpdir) / "sudoers"
        staged.write_text(content, encoding="utf-8")
        print("Installing a sudo rule for openfortivpn (your macOS login password is required once):")
        result = subprocess.run(
            [
                system.SUDO,
                "/bin/sh",
                "-c",
                script,
                "sh",
                str(staged),
                str(paths.SUDOERS_FILE),
                str(paths.SUDOERS_FILE.parent),
                system.VISUDO,
                system.INSTALL,
                system.ROOT_GROUP,
            ],
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError("the sudo rule could not be validated or installed")


def remove_rule() -> None:
    subprocess.run([system.SUDO, "rm", "-f", str(paths.SUDOERS_FILE)], check=False)


def audit_binary(binary: str) -> list[str]:
    """Report path components a non-root process could modify.

    If anything on the path to the binary is user-writable (typical for
    Homebrew), malware already running as you could replace openfortivpn and
    use the sudo rule to gain root. This is reported, not hidden.
    """
    findings: list[str] = []
    path = Path(os.path.realpath(binary))
    for part in [path, *path.parents]:
        try:
            st = part.stat()
        except OSError:
            continue
        if st.st_uid != 0 or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            findings.append(str(part))
    return findings
