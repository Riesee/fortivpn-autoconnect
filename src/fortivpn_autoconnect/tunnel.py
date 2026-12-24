"""Driving openfortivpn through a pseudo-terminal.

The password and the one-time code are typed into openfortivpn's own prompts;
they never appear on a command line, in the environment, or in logs.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys

import pexpect

from . import privileges, system
from .config import Config
from .otp import MessagesSource

log = logging.getLogger(__name__)

PASSWORD_PROMPT = r"(?i)password[^\r\n]*:"  # noqa: S105 - prompt pattern, not a secret
OTP_PROMPT = r"(?i)(two-factor|token|one-time|otp)[^\r\n]*:"
TUNNEL_UP = r"Tunnel is up and running"
ERROR_LINE = r"ERROR:"


class FatalError(RuntimeError):
    """Retrying will not help (wrong credentials, untrusted certificate, missing sudo rule)."""


class TransientError(RuntimeError):
    """Worth retrying later (timeouts, network problems, no SMS received)."""


def _drain(child: pexpect.spawn) -> str:
    with contextlib.suppress(pexpect.TIMEOUT):
        child.expect(pexpect.EOF, timeout=5)
    after = child.after if isinstance(child.after, str) else ""
    return (child.before or "") + after


def classify_error(text: str) -> Exception:
    text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()
    cert = re.search(r"--trusted-cert\s+([0-9a-f]{64})", text)
    if cert:
        return FatalError(
            "The gateway certificate is not trusted. After verifying it out of band, set\n"
            f"  VPN_TRUSTED_CERT={cert.group(1)}\n"
            "in your .env and run `fortivpn-autoconnect setup` again."
        )
    if re.search(r"(?i)a password is required|not allowed to execute|may not run sudo", text):
        return FatalError("sudo rule missing or outdated. Run: fortivpn-autoconnect setup")
    if re.search(r"(?i)could not authenticate|permission denied|login failed", text):
        return FatalError("Authentication failed (username, password or one-time code).")
    return TransientError(text.splitlines()[-1] if text else "openfortivpn exited unexpectedly")


def start(cfg: Config, password: str, otp: MessagesSource, verbose: bool = False) -> pexpect.spawn:
    """Bring the tunnel up and return the running openfortivpn process."""
    binary = system.find_openfortivpn(cfg.openfortivpn_path)
    cmd = privileges.openfortivpn_command(cfg, binary)

    log.info("Connecting to %s as %s", cfg.gateway, cfg.vpn_username)
    system.write_state("connecting")
    child = pexpect.spawn(system.SUDO, ["-n", *cmd], encoding="utf-8", timeout=30)
    if verbose:
        child.logfile_read = sys.stdout  # output only; what we send is never logged

    try:
        index = child.expect([PASSWORD_PROMPT, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT])
        if index != 0:
            raise classify_error(_drain(child) if index == 1 else (child.before or "no password prompt"))
        try:
            otp.prepare()
        except RuntimeError as exc:
            raise TransientError(str(exc)) from exc
        child.sendline(password)

        index = child.expect([OTP_PROMPT, TUNNEL_UP, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT])
        if index == 0:
            log.info("Waiting for the SMS code...")
            system.write_state("waiting_otp")
            code = otp.wait(cfg.otp_timeout)
            if not code:
                system.notify("No SMS code received. Is Text Message Forwarding enabled on your iPhone?")
                raise TransientError(f"no SMS code within {cfg.otp_timeout} seconds")
            child.sendline(code)
            index = child.expect([TUNNEL_UP, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT], timeout=60) + 1
        if index != 1:
            raise classify_error(_drain(child) if index == 2 else (child.before or "timed out"))
        return child
    except BaseException:
        stop(child)
        raise


def stop(child: pexpect.spawn | None) -> None:
    """Send Ctrl+C so openfortivpn restores routes and DNS before exiting."""
    if child is None or not child.isalive():
        return
    log.info("Disconnecting...")
    try:
        child.sendintr()
        child.expect(pexpect.EOF, timeout=10)
    except (pexpect.ExceptionPexpect, OSError):
        pass
    if child.isalive():
        child.terminate(force=True)
