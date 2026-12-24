"""The connection supervisor: connect, watch, reconnect, optionally follow a Docker Compose project."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import pexpect

from . import system, tunnel
from .config import Config
from .otp import MessagesSource

log = logging.getLogger(__name__)

BACKOFF = (10, 30, 60, 120, 300)  # seconds between failed attempts; each attempt sends an SMS
POLL = 5
FATAL_WAIT = 15 * 60  # after e.g. an authentication failure, in service mode


def compose_project_running(project: str) -> bool:
    """True if at least one container of the Compose project is running. False if Docker is not running."""
    docker = system.find_docker()
    if not docker:
        return False
    try:
        result = system.run([docker, "ps", "-q", "--filter", f"label=com.docker.compose.project={project}"], timeout=15)
    except Exception:  # noqa: BLE001 - Docker being unavailable just means "not running"
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


class Supervisor:
    def __init__(
        self,
        cfg: Config,
        password: str,
        otp: MessagesSource,
        *,
        verbose: bool = False,
        follow_project: str = "",
        once: bool = False,
        service: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.cfg = cfg
        self.password = password
        self.otp = otp
        self.verbose = verbose
        self.project = follow_project
        self.once = once
        self.service = service
        self.clock = clock
        self.sleep = sleep

        self.child: pexpect.spawn | None = None
        self.failures = 0
        self.next_try = 0.0
        self.fatal = False
        self.last_error = ""
        self.connected_at = 0.0
        self.ip = ""
        self._last_wanted: bool | None = None
        self.paused = False

    # -- helpers -------------------------------------------------------------
    def wanted(self) -> bool:
        if not self.project:
            return True
        wanted = compose_project_running(self.project)
        if wanted != self._last_wanted:
            log.info("Compose project '%s' is %s.", self.project, "running" if wanted else "not running")
            self._last_wanted = wanted
        return wanted

    def _handle_request(self) -> None:
        action = system.take_request()
        if action is None:
            return
        log.info("Control request: %s", action)
        if action in ("reconnect", "pause") and self.child is not None:
            tunnel.stop(self.child)
            self.child = None
        if action == "reconnect":
            self.paused = False
            self.failures = 0
            self.fatal = False
            self.next_try = 0.0
        elif action == "pause":
            self.paused = True
        elif action == "resume":
            self.paused = False
            self.next_try = 0.0

    def _publish_state(self, wanted: bool) -> None:
        common = {"project": self.project, "last_error": self.last_error}
        if self.paused:
            system.write_state("paused", **common)
        elif self.child is not None and self.child.isalive():
            system.write_state("connected", since=self.connected_at, ip=self.ip, **common)
        elif wanted:
            system.write_state(
                "error" if self.fatal else "retry", retry_in=max(0, int(self.next_try - self.clock())), **common
            )
        else:
            system.write_state("idle", **common)

    def _connect(self) -> bool:
        try:
            self.child = tunnel.start(self.cfg, self.password, self.otp, self.verbose)
        except tunnel.TransientError as exc:
            delay = BACKOFF[min(self.failures, len(BACKOFF) - 1)]
            self.failures += 1
            self.last_error = str(exc)[:150]
            log.error("%s - retrying in %d s", exc, delay)
            self.next_try = self.clock() + delay
            return False
        except tunnel.FatalError as exc:
            if not self.service:
                raise
            self.fatal = True
            self.last_error = str(exc).splitlines()[0][:150]
            log.error("%s - waiting %d min before retrying", exc, FATAL_WAIT // 60)
            system.notify(self.last_error)
            self.next_try = self.clock() + FATAL_WAIT
            return False
        self.failures = 0
        self.fatal = False
        self.last_error = ""
        self.connected_at = time.time()
        self.sleep(1)
        self.ip = getattr(self.child, "ip", "") or system.tunnel_ip()
        log.info("VPN connected%s.", f" ({self.ip})" if self.ip else "")
        system.notify("VPN connected")
        return True

    # -- main loop -------------------------------------------------------------
    def run(self) -> int:
        try:
            while True:
                self._handle_request()
                wanted = self.wanted() and not self.paused

                if self.child is not None and not self.child.isalive():
                    log.warning("Tunnel closed.")
                    self.child = None
                    if self.once:
                        return 0
                    if wanted:
                        system.notify("VPN connection lost, reconnecting")
                        self.next_try = self.clock() + 3

                if wanted and self.child is None and self.clock() >= self.next_try:
                    if not self._connect() and self.once:
                        return 1
                elif not wanted and self.child is not None:
                    tunnel.stop(self.child)
                    self.child = None
                    self.failures = 0
                    system.notify("VPN disconnected")

                self._publish_state(wanted)

                if self.child is not None:
                    try:  # waiting on the child also drains its output so the pty buffer never fills
                        self.child.expect([pexpect.EOF, pexpect.TIMEOUT], timeout=POLL)
                    except (pexpect.ExceptionPexpect, OSError):
                        self.sleep(POLL)
                else:
                    self.sleep(POLL)
        finally:
            tunnel.stop(self.child)
            system.write_state("stopped")
