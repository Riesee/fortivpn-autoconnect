import sys

import pexpect
import pytest

from fortivpn_autoconnect.procs import PipeProcess

ECHO = "import sys\nprint('Password:', flush=True)\nline = sys.stdin.readline()\nprint('got ' + line.strip())"


def test_expect_sendline_and_eof():
    child = PipeProcess([sys.executable, "-c", ECHO], timeout=10)
    assert child.expect([r"Password:", pexpect.EOF]) == 0
    child.sendline("hunter2")
    assert child.expect([r"got (\w+)"]) == 0
    assert child.match.group(1) == "hunter2"
    assert child.expect([r"never", pexpect.EOF]) == 1
    assert not child.isalive() or child.proc.wait(5) == 0


def test_timeout_and_eof_exceptions():
    child = PipeProcess([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.3)
    assert child.expect([r"x", pexpect.TIMEOUT]) == 1
    with pytest.raises(pexpect.TIMEOUT):
        child.expect([r"x"], timeout=0.2)
    child.terminate(force=True)
    with pytest.raises(pexpect.EOF):
        child.expect([r"x"], timeout=5)


def test_earliest_match_wins():
    child = PipeProcess([sys.executable, "-c", "print('first second', flush=True)"], timeout=5)
    assert child.expect([r"second", r"first"]) == 1
