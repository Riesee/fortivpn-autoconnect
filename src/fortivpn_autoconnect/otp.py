"""Reading SMS one-time passwords from the macOS Messages database.

With iPhone *Text Message Forwarding* enabled, SMS messages arrive in
``~/Library/Messages/chat.db``. The database is opened strictly read-only and
only messages that arrive *after* a login attempt starts are considered.
Nothing from the database is stored, and logged message text is masked.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

POLL_INTERVAL = 1.0


def build_pattern(min_digits: int, max_digits: int) -> re.Pattern[str]:
    # A standalone run of digits: not part of a word (e.g. "B038"), a date (12/2026) or a time (11:15).
    return re.compile(rf"(?<![\w/:.])(\d{{{min_digits},{max_digits}}})(?![\w/:])")


def extract_otp(text: str, marker: str, min_digits: int = 4, max_digits: int = 8) -> str | None:
    """Return the first standalone code that follows ``marker`` in ``text``."""
    start = text.find(marker)
    if start < 0:
        return None
    match = build_pattern(min_digits, max_digits).search(text, start + len(marker))
    return match.group(1) if match else None


def mask(text: str, code: str | None = None, limit: int = 160) -> str:
    if code:
        text = text.replace(code, "[CODE]", 1)
    return re.sub(r"\d", "#", text[:limit])


def _decode(text: str | None, body: bytes | None) -> str:
    # Recent macOS versions keep the message text in the `attributedBody` blob instead of `text`.
    if text:
        return text
    return bytes(body).decode("utf-8", "ignore") if body else ""


class MessagesSource:
    def __init__(self, marker: str, min_digits: int = 4, max_digits: int = 8, db: Path | None = None):
        self.marker = marker
        self.min_digits = min_digits
        self.max_digits = max_digits
        self.db = db or paths.MESSAGES_DB
        self._baseline: int | None = None

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(f"{self.db.as_uri()}?mode=ro", uri=True, timeout=5)

    def available(self) -> bool:
        try:
            con = self._connect()
            try:
                con.execute("SELECT 1 FROM message LIMIT 1")
            finally:
                con.close()
        except sqlite3.Error:
            ok = False
        else:
            ok = True
        try:  # remembered for `status` and the menu bar (the service may have access when Terminal does not)
            if ok:
                paths.ensure_private_dir(paths.STATE_DIR)
                paths.MESSAGES_OK_MARKER.touch(mode=0o600)
            else:
                paths.MESSAGES_OK_MARKER.unlink(missing_ok=True)
        except OSError:
            pass
        return ok

    def prepare(self) -> None:
        """Remember the newest message *before* the password is sent; only later ones can hold our code."""
        try:
            con = self._connect()
            try:
                self._baseline = con.execute("SELECT COALESCE(MAX(ROWID), 0) FROM message").fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error as exc:
            raise RuntimeError(
                f"cannot read the Messages database ({exc}); see 'Full Disk Access' in the README"
            ) from exc

    def fetch(self) -> str | None:
        if self._baseline is None:
            raise RuntimeError("prepare() must be called before fetch()")
        con = self._connect()
        try:
            rows = con.execute(
                "SELECT text, attributedBody FROM message "
                "WHERE ROWID > ? AND is_from_me = 0 ORDER BY ROWID DESC LIMIT 20",
                (self._baseline,),
            ).fetchall()
        finally:
            con.close()
        for text, body in rows:
            message = _decode(text, body)
            code = extract_otp(message, self.marker, self.min_digits, self.max_digits)
            if code:
                start = message.find(self.marker)
                log.info("OTP message received: %r", mask(message[start:], code))
                return code
        return None

    def wait(self, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        warned = False
        while time.monotonic() < deadline:
            try:
                code = self.fetch()
            except sqlite3.Error as exc:
                if not warned:
                    log.warning("Messages database not readable: %s", exc)
                    warned = True
                code = None
            if code:
                return code
            time.sleep(POLL_INTERVAL)
        self.diagnose()
        return None

    def diagnose(self) -> None:
        """Log why no code was found: the latest messages containing the marker, digits masked."""
        try:
            con = self._connect()
            try:
                rows = con.execute(
                    "SELECT ROWID, text, attributedBody FROM message "
                    "WHERE is_from_me = 0 AND (instr(text, ?) > 0 OR instr(attributedBody, CAST(? AS BLOB)) > 0) "
                    "ORDER BY ROWID DESC LIMIT 3",
                    (self.marker, self.marker),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error as exc:
            log.warning("Diagnostics: Messages database not readable: %s", exc)
            return
        if not rows:
            log.info(
                "Diagnostics: no message containing %r exists in Messages. Is Text Message Forwarding on?", self.marker
            )
        for rowid, text, body in rows:
            message = _decode(text, body)
            start = max(message.find(self.marker), 0)
            log.info(
                "Diagnostics: message %s (new: %s, code found: %s): %r",
                rowid,
                self._baseline is not None and rowid > self._baseline,
                extract_otp(message, self.marker, self.min_digits, self.max_digits) is not None,
                mask(message[start:]),
            )
