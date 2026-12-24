"""Bringing the tunnel up and down.

* macOS: openfortivpn, started through the pinned sudo rule, driven via a pseudo-terminal.
* Windows: openconnect (``--protocol=fortinet``), started from an elevated process, driven via pipes.

The password and the one-time code are typed into the client's own prompts;
they never appear on a command line, in the environment, or in logs.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys
from typing import Protocol

import pexpect

from . import paths, privileges, system

log = logging.getLogger(__name__)

PASSWORD_PROMPT = r"(?i)password[^\r\n]*:"  # noqa: S105 - prompt pattern, not a secret
OTP_PROMPT = r"(?i)(two-factor|token|one-time|otp)[^\r\n]*:"
TUNNEL_UP = r"Tunnel is up and running"
ERROR_LINE = r"ERROR:"

# openconnect (Windows)
OC_OTP_PROMPT = r"(?i)(two-factor|token|one-time|otp|passcode|verification code|response)[^\r\n]*:"
OC_CERT_PROMPT = r"Enter 'yes' to accept"
OC_CONNECTED = r"(?i)(?:connected as|configured as)\s+([0-9]{1,3}(?:\.[0-9]{1,3}){3})"


class OtpSource(Protocol):
    def prepare(self) -> None: ...

    def wait(self, timeout: float) -> str | None: ...


class FatalError(RuntimeError):
    """Retrying will not help (wrong credentials, untrusted certificate, missing privileges)."""


class TransientError(RuntimeError):
    """Worth retrying later (timeouts, network problems, no SMS received)."""


def _drain(child) -> str:
    with contextlib.suppress(pexpect.TIMEOUT, pexpect.EOF):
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
    servercert = re.search(r"--servercert\s+(pin-sha256:[A-Za-z0-9+/]{43}=)", text)
    if servercert:
        return FatalError(
            "The gateway certificate is not trusted. After verifying it out of band, set\n"
            f"  VPN_SERVERCERT={servercert.group(1)}\n"
            "in your .env and run `fortivpn-autoconnect setup` again."
        )
    if re.search(r"(?i)a password is required|not allowed to execute|may not run sudo", text):
        return FatalError("sudo rule missing or outdated. Run: fortivpn-autoconnect setup")
    if re.search(r"(?i)failed to open tun|wintun|access is denied|requires? administrator", text):
        return FatalError("openconnect needs administrator rights. Install the service from an elevated terminal.")
    if re.search(
        r"(?i)could not authenticate|permission denied|login failed|authentication failed"
        r"|failed to complete authentication|invalid (?:password|credentials)",
        text,
    ):
        return FatalError("Authentication failed (username, password or one-time code).")
    return TransientError(text.splitlines()[-1] if text else "VPN client exited unexpectedly")


def _wait_for_code(cfg, otp: OtpSource) -> str:
    log.info("Waiting for the SMS code...")
    system.write_state("waiting_otp")
    code = otp.wait(cfg.otp_timeout)
    if not code:
        system.notify("No SMS code received. Check the forwarding on your phone.")
        raise TransientError(f"no SMS code within {cfg.otp_timeout} seconds")
    return code


def _prepare(otp: OtpSource) -> None:
    try:
        otp.prepare()
    except RuntimeError as exc:
        raise TransientError(str(exc)) from exc


def _start_openfortivpn(cfg, password: str, otp: OtpSource, verbose: bool):
    binary = system.find_openfortivpn(cfg.openfortivpn_path)
    cmd = privileges.openfortivpn_command(cfg, binary)
    child = pexpect.spawn(system.SUDO, ["-n", *cmd], encoding="utf-8", timeout=30)
    if verbose:
        child.logfile_read = sys.stdout  # output only; what we send is never logged
    try:
        index = child.expect([PASSWORD_PROMPT, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT])
        if index != 0:
            raise classify_error(_drain(child) if index == 1 else (child.before or "no password prompt"))
        _prepare(otp)
        child.sendline(password)

        index = child.expect([OTP_PROMPT, TUNNEL_UP, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT])
        if index == 0:
            child.sendline(_wait_for_code(cfg, otp))
            index = child.expect([TUNNEL_UP, ERROR_LINE, pexpect.EOF, pexpect.TIMEOUT], timeout=60) + 1
        if index != 1:
            raise classify_error(_drain(child) if index == 2 else (child.before or "timed out"))
        return child
    except BaseException:
        stop(child)
        raise


def openconnect_command(cfg, binary: str) -> list[str]:
    cmd = [binary, "--protocol=fortinet", "--user", cfg.vpn_username]
    if cfg.vpn_servercert:
        cmd += ["--servercert", cfg.vpn_servercert]
    cmd.append(cfg.gateway)
    return cmd


def _start_openconnect(cfg, password: str, otp: OtpSource, verbose: bool):
    from .procs import PipeProcess

    if not system.is_admin():
        raise FatalError(
            "openconnect must run with administrator rights (use the installed service, or an elevated terminal)."
        )
    binary = system.find_openconnect(cfg.openconnect_path)
    child = PipeProcess(openconnect_command(cfg, binary), timeout=30)
    if verbose:
        child.logfile_read = sys.stdout
    try:
        index = child.expect([PASSWORD_PROMPT, OC_CERT_PROMPT, pexpect.EOF, pexpect.TIMEOUT])
        if index == 1:
            child.sendline("no")  # never accept an unverified certificate
            raise classify_error(child.before + _drain(child))
        if index != 0:
            raise classify_error(child.before or "no password prompt")
        _prepare(otp)
        child.sendline(password)

        index = child.expect([OC_OTP_PROMPT, OC_CONNECTED, PASSWORD_PROMPT, pexpect.EOF, pexpect.TIMEOUT], timeout=60)
        if index == 0:
            child.sendline(_wait_for_code(cfg, otp))
            index = child.expect(
                [OC_OTP_PROMPT, OC_CONNECTED, PASSWORD_PROMPT, pexpect.EOF, pexpect.TIMEOUT], timeout=60
            )
        if index == 2 or (index == 0):  # asked again: the password or code was rejected
            raise FatalError("Authentication failed (username, password or one-time code).")
        if index != 1:
            raise classify_error(child.before or "timed out")
        child.ip = child.match.group(1) if child.match else ""
        return child
    except BaseException:
        stop(child)
        raise


def start(cfg, password: str, otp: OtpSource, verbose: bool = False):
    """Bring the tunnel up and return the running VPN client process."""
    log.info("Connecting to %s as %s", cfg.gateway, cfg.vpn_username)
    system.write_state("connecting")
    if paths.IS_WINDOWS:
        return _start_openconnect(cfg, password, otp, verbose)
    return _start_openfortivpn(cfg, password, otp, verbose)


def stop(child) -> None:
    """Ask the client to disconnect so it restores routes and DNS before exiting."""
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
