"""Reading SMS one-time passwords forwarded by your phone through an ntfy relay.

The phone (an iOS Shortcuts automation or an Android SMS forwarder app)
POSTs the OTP SMS to a secret ntfy topic over HTTPS; this module reads it.
It works with any phone and any desktop OS, and it is the default on Windows.

Security properties:

* HTTPS only, certificate verification always on, redirects refused.
* The topic name is a 32+ character random secret (``relay setup`` generates
  one); an optional access token is sent as a Bearer header for self-hosted or
  access-controlled servers.
* Only messages published *after* a login attempt starts and containing
  ``OTP_MARKER`` are considered; every digit is masked in logs.
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

from .config import Config
from .otp import extract_otp, mask

log = logging.getLogger(__name__)

POLL_INTERVAL = 3.0
BASELINE_WINDOW = "10m"
USER_AGENT = "fortivpn-autoconnect"


class RelayError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib API
        raise RelayError(f"relay server tried to redirect to {newurl}; refusing")


def _default_opener() -> urllib.request.OpenerDirector:
    """HTTPS with certificate verification, and no redirects."""
    return urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def new_topic() -> str:
    """A 43-character URL-safe random topic name (256 bits of entropy)."""
    return secrets.token_urlsafe(32)


def message_text(raw: str) -> str:
    """Unwrap JSON payloads (e.g. Android forwarders) to the SMS text; plain text passes through."""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(data, dict):
        for key in ("text", "message", "body", "sms"):
            if isinstance(data.get(key), str):
                return data[key]
    return raw


class RelaySource:
    name = "relay"

    def __init__(self, cfg: Config, opener: urllib.request.OpenerDirector | None = None):
        self.cfg = cfg
        self.opener = opener or _default_opener()
        self._seen: set[str] | None = None
        self._since = 0

    # -- HTTP helpers ------------------------------------------------------------
    def _request(self, query: str) -> urllib.request.Request:
        url = f"{self.cfg.relay_topic_url}/json?{query}"
        if not url.startswith("https://"):  # also enforced by config validation
            raise RelayError("relay URL must use https")
        request = urllib.request.Request(url)  # noqa: S310 - scheme checked above
        request.add_header("User-Agent", USER_AGENT)
        request.add_header("Accept", "application/x-ndjson")
        if self.cfg.relay_token:
            request.add_header("Authorization", f"Bearer {self.cfg.relay_token}")
        return request

    @staticmethod
    def _events(lines: Iterator[bytes]) -> Iterator[dict]:
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("event") == "message":
                yield event

    def _poll(self, since: str) -> list[dict]:
        try:
            with self.opener.open(self._request(f"poll=1&since={since}"), timeout=15) as response:
                return list(self._events(iter(response.readline, b"")))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise RelayError("relay server refused access (check RELAY_TOKEN)") from exc
            raise RelayError(f"relay server error: HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise RelayError(f"relay server unreachable: {exc}") from exc

    # -- OTP source interface ----------------------------------------------------------
    def available(self) -> bool:
        try:
            self._poll("latest")
        except RelayError as exc:
            log.warning("%s", exc)
            return False
        return True

    def prepare(self) -> None:
        """Remember messages that already exist, so an old code is never reused."""
        self._since = int(time.time()) - 60  # tolerate clock skew between this machine and the server
        self._seen = {str(event.get("id")) for event in self._poll(BASELINE_WINDOW)}

    def _accept(self, event: dict) -> str | None:
        if self._seen is None:
            raise RuntimeError("prepare() must be called before fetch()")
        event_id = str(event.get("id"))
        if event_id in self._seen:
            return None
        self._seen.add(event_id)
        text = message_text(str(event.get("message", "")))
        code = extract_otp(text, self.cfg.otp_marker, self.cfg.otp_min_digits, self.cfg.otp_max_digits)
        if code:
            start = text.find(self.cfg.otp_marker)
            log.info("OTP message received via relay: %r", mask(text[start:], code))
        return code

    def fetch(self) -> str | None:
        for event in self._poll(str(self._since)):
            code = self._accept(event)
            if code:
                return code
        return None

    def _stream(self, deadline: float) -> str | None:
        """One long-lived request: the server pushes the message as soon as the phone sends it."""
        remaining = max(1.0, deadline - time.monotonic())
        with self.opener.open(self._request(f"since={self._since}"), timeout=min(remaining, 60)) as response:
            while time.monotonic() < deadline:
                try:
                    line = response.readline()
                except (socket.timeout, TimeoutError):
                    return None
                if not line:
                    return None
                for event in self._events(iter([line])):
                    code = self._accept(event)
                    if code:
                        return code
        return None

    def wait(self, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                code = self._stream(deadline)
                if code:
                    return code
            except (urllib.error.URLError, OSError, RelayError) as exc:
                log.debug("relay stream interrupted (%s); polling instead", exc)
                try:
                    code = self.fetch()
                except RelayError as poll_error:
                    log.warning("%s", poll_error)
                    code = None
                if code:
                    return code
                time.sleep(POLL_INTERVAL)
        self.diagnose()
        return None

    def diagnose(self) -> None:
        try:
            events = self._poll(BASELINE_WINDOW)
        except RelayError as exc:
            log.warning("Diagnostics: %s", exc)
            return
        if not events:
            log.info(
                "Diagnostics: the relay topic received no messages in the last %s. Check the automation on your phone.",
                BASELINE_WINDOW,
            )
        for event in events[-3:]:
            text = message_text(str(event.get("message", "")))
            log.info("Diagnostics: relay message (marker found: %s): %r", self.cfg.otp_marker in text, mask(text[:160]))
