import itertools

import pytest

from fortivpn_autoconnect import loop, system, tunnel


class FakeChild:
    def __init__(self, lifetime):
        self.lifetime = lifetime

    def isalive(self):
        return self.lifetime > 0

    def expect(self, *args, **kwargs):
        self.lifetime -= 1

    def sendintr(self):
        self.lifetime = 0

    def terminate(self, force=False):
        self.lifetime = 0


class Stop(Exception):
    pass


@pytest.fixture
def harness(cfg, monkeypatch):
    events = []
    monkeypatch.setattr(system, "notify", lambda *a, **k: None)
    monkeypatch.setattr(system, "tunnel_ip", lambda: "10.0.0.2")

    def stop(child):
        if child is not None and child.isalive():
            events.append("stop")
            child.lifetime = 0

    monkeypatch.setattr(tunnel, "stop", stop)
    return events


def make_supervisor(cfg, **kwargs):
    clock = itertools.count(0, 10)
    return loop.Supervisor(cfg, "pw", otp=None, clock=lambda: next(clock), sleep=lambda s: None, **kwargs)


def test_follows_compose_project_and_reconnects(cfg, monkeypatch, harness):
    lifetimes = iter([3, 100])

    def start(*args):
        harness.append("connect")
        return FakeChild(next(lifetimes))

    monkeypatch.setattr(tunnel, "start", start)
    states = iter([False] * 2 + [True] * 12 + [False] * 3)

    def running(project):
        try:
            return next(states)
        except StopIteration:
            raise Stop from None

    monkeypatch.setattr(loop, "compose_project_running", running)
    with pytest.raises(Stop):
        make_supervisor(cfg, follow_project="demo", service=True).run()
    assert harness == ["connect", "connect", "stop"]
    assert system.read_state()["state"] == "stopped"


def test_transient_errors_back_off(cfg, monkeypatch, harness):
    attempts = []

    def start(*args):
        attempts.append(1)
        if len(attempts) >= 4:
            raise Stop
        raise tunnel.TransientError("no SMS code")

    monkeypatch.setattr(tunnel, "start", start)
    supervisor = make_supervisor(cfg, service=True)
    with pytest.raises(Stop):
        supervisor.run()
    assert supervisor.failures == 3
    assert supervisor.last_error == "no SMS code"


def test_fatal_error_pauses_in_service_mode(cfg, monkeypatch, harness):
    monkeypatch.setattr(tunnel, "start", lambda *a: (_ for _ in ()).throw(tunnel.FatalError("bad password")))
    supervisor = make_supervisor(cfg, service=True)
    calls = iter(range(3))
    monkeypatch.setattr(supervisor, "_publish_state", lambda wanted: next(calls))
    with pytest.raises(StopIteration):
        supervisor.run()
    assert supervisor.fatal
    assert supervisor.next_try > supervisor.clock() + 60


def test_fatal_error_raises_in_foreground(cfg, monkeypatch, harness):
    monkeypatch.setattr(tunnel, "start", lambda *a: (_ for _ in ()).throw(tunnel.FatalError("bad password")))
    with pytest.raises(tunnel.FatalError):
        make_supervisor(cfg).run()


def test_once_returns_when_tunnel_closes(cfg, monkeypatch, harness):
    monkeypatch.setattr(tunnel, "start", lambda *a: FakeChild(2))
    assert make_supervisor(cfg, once=True).run() == 0


def test_control_requests_reconnect_and_pause(cfg, monkeypatch, harness):
    from fortivpn_autoconnect import system as sysmod

    monkeypatch.setattr(tunnel, "start", lambda *a: (harness.append("connect"), FakeChild(100))[1])
    supervisor = make_supervisor(cfg, service=True)
    script = iter([None, "reconnect", None, "pause", None, "resume", None])

    def take():
        try:
            return next(script)
        except StopIteration:
            raise Stop from None

    monkeypatch.setattr(sysmod, "take_request", take)
    with pytest.raises(Stop):
        supervisor.run()
    assert harness == ["connect", "stop", "connect", "stop", "connect", "stop"]
    assert not supervisor.paused
