import os
import stat

from fortivpn_autoconnect import paths, system

from .conftest import posix_only


def test_notify_passes_text_as_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(system, "run", lambda args, timeout=30, **kw: calls.append(args))
    evil = 'x" & do shell script "touch /tmp/pwned" & "'
    system.notify(evil)
    args = calls[0]
    scripts = [args[i + 1] for i, a in enumerate(args) if a == "-e"]
    assert all(evil not in s for s in scripts)  # never spliced into AppleScript source
    assert evil in args  # only passed as an argv item


@posix_only
def test_state_file_is_private(isolated_paths):
    system.write_state("connected", ip="10.0.0.2")
    assert system.read_state()["state"] == "connected"
    assert stat.S_IMODE(os.stat(paths.STATE_FILE).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(paths.STATE_DIR).st_mode) == 0o700


def test_read_state_tolerates_garbage(isolated_paths):
    paths.STATE_DIR.mkdir(parents=True)
    paths.STATE_FILE.write_text("{not json")
    assert system.read_state() == {}
