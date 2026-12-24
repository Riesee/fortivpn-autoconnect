"""A tiny pexpect-compatible wrapper around a pipe-connected subprocess.

pexpect's pseudo-terminal ``spawn`` is POSIX-only. openconnect reads its
prompts from stdin when stdin is not a terminal, so on Windows a plain pipe is
enough. Only the subset of the pexpect API used by this project is provided:
``expect``, ``sendline``, ``isalive``, ``sendintr``, ``terminate``, ``before``,
``after``, ``match`` and ``logfile_read``.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
from typing import IO

import pexpect

_IS_WINDOWS = sys.platform == "win32"


class PipeProcess:
    def __init__(self, args: list[str], timeout: float = 30, encoding: str = "utf-8"):
        creationflags = 0
        if _IS_WINDOWS:
            creationflags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        self.proc = subprocess.Popen(  # noqa: S603 - argument list, no shell
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        self.timeout = timeout
        self.encoding = encoding
        self.before = ""
        self.after: str | type = ""
        self.match: re.Match[str] | None = None
        self.logfile_read: IO[str] | None = None
        self._buffer = ""
        self._eof = False
        self._cond = threading.Condition()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        stream = self.proc.stdout
        if stream is None:  # pragma: no cover - always a pipe
            raise RuntimeError("no stdout pipe")
        while True:
            chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(1)
            if not chunk:
                break
            text = chunk.decode(self.encoding, errors="replace")
            if self.logfile_read is not None:
                self.logfile_read.write(text)
                self.logfile_read.flush()
            with self._cond:
                self._buffer += text
                self._cond.notify_all()
        with self._cond:
            self._eof = True
            self._cond.notify_all()

    def expect(self, patterns, timeout: float | None = -1) -> int:
        if not isinstance(patterns, list):
            patterns = [patterns]
        compiled = [re.compile(p) if isinstance(p, str) else p for p in patterns]
        wait = self.timeout if timeout == -1 else timeout
        deadline = None if wait is None else time.monotonic() + wait
        with self._cond:
            while True:
                best: tuple[int, int, re.Match[str]] | None = None
                for index, pattern in enumerate(compiled):
                    if isinstance(pattern, re.Pattern):
                        found = pattern.search(self._buffer)
                        if found and (best is None or found.start() < best[2].start()):
                            best = (index, found.start(), found)
                if best is not None:
                    index, _, found = best
                    self.before = self._buffer[: found.start()]
                    self.after = found.group(0)
                    self.match = found
                    self._buffer = self._buffer[found.end() :]
                    return index
                if self._eof:
                    self.before, self._buffer = self._buffer, ""
                    self.after = pexpect.EOF
                    if pexpect.EOF in patterns:
                        return patterns.index(pexpect.EOF)
                    raise pexpect.EOF("end of output")
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    self.before = self._buffer
                    self.after = pexpect.TIMEOUT
                    if pexpect.TIMEOUT in patterns:
                        return patterns.index(pexpect.TIMEOUT)
                    raise pexpect.TIMEOUT("timeout")
                self._cond.wait(remaining)

    def sendline(self, text: str = "") -> None:
        if self.proc.stdin is None:  # pragma: no cover - always a pipe
            raise RuntimeError("no stdin pipe")
        self.proc.stdin.write((text + "\n").encode(self.encoding))
        self.proc.stdin.flush()

    def isalive(self) -> bool:
        return self.proc.poll() is None

    def sendintr(self) -> None:
        if not self.isalive():
            return
        if _IS_WINDOWS:
            # A console-less child cannot receive Ctrl+Break; ending the process removes the Wintun
            # adapter together with its routes and DNS settings.
            self.proc.terminate()
        else:
            os.kill(self.proc.pid, signal.SIGINT)

    def terminate(self, force: bool = False) -> None:
        if self.isalive():
            if force:
                self.proc.kill()
            else:
                self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
