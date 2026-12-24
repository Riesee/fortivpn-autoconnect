import io
import json
import logging

import pytest

from fortivpn_autoconnect import config, relay

from .conftest import VALID_ENV

TOPIC = "T" * 43


def event(event_id, message, kind="message"):
    return {"id": event_id, "time": 1, "event": kind, "topic": TOPIC, "message": message}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Serves ntfy-style ndjson; `stream` holds what the server pushes after prepare()."""

    def __init__(self, baseline, stream=()):
        self.baseline = list(baseline)
        self.stream = list(stream)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        url = request.full_url
        events = self.baseline + (self.stream if "since=10m" not in url else [])
        body = "\n".join(json.dumps(e) for e in events) + "\n"
        return FakeResponse(body.encode())


def make(tmp_path, opener, **extra):
    values = dict(VALID_ENV, OTP_SOURCE="relay", RELAY_TOPIC=TOPIC, **extra)
    cfg = config.validate(values, tmp_path / ".env")
    return relay.RelaySource(cfg, opener=opener)


def test_new_code_is_accepted_old_one_ignored(tmp_path):
    opener = FakeOpener(
        baseline=[event("old", "ACME OTP: 111111")],
        stream=[event("ka", "", kind="keepalive"), event("new", "ACME OTP: 222222")],
    )
    source = make(tmp_path, opener)
    source.prepare()
    assert source.wait(timeout=2) == "222222"


def test_android_json_payload_is_unwrapped(tmp_path):
    payload = json.dumps({"from": "ACME", "text": "ACME OTP: Your code is 482913 (\u0131)", "sentStamp": 1})
    source = make(tmp_path, FakeOpener(baseline=[], stream=[event("n", payload)]))
    source.prepare()
    assert source.fetch() == "482913"


def test_messages_without_marker_are_ignored(tmp_path):
    source = make(tmp_path, FakeOpener(baseline=[], stream=[event("n", "Your bank code 123456")]))
    source.prepare()
    assert source.fetch() is None


def test_token_is_sent_as_bearer_header(tmp_path):
    opener = FakeOpener(baseline=[])
    source = make(tmp_path, opener, RELAY_TOKEN="tk_abcdefghijklmnop")
    source.prepare()
    request = opener.requests[0]
    assert request.get_header("Authorization") == "Bearer tk_abcdefghijklmnop"
    assert request.full_url.startswith(f"https://ntfy.sh/{TOPIC}/json?")


def test_logs_mask_the_code(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    source = make(tmp_path, FakeOpener(baseline=[], stream=[event("n", "ACME OTP: 482913")]))
    source.prepare()
    assert source.fetch() == "482913"
    source.diagnose()
    assert "482913" not in caplog.text


def test_redirects_are_refused():
    handler = relay._NoRedirect()
    with pytest.raises(relay.RelayError, match="redirect"):
        handler.redirect_request(None, None, 302, "Found", {}, "http://evil.example/")


def test_new_topic_is_long_and_url_safe():
    topic = relay.new_topic()
    assert len(topic) >= 43
    assert config._RELAY_TOPIC_RE.match(topic)
    assert topic != relay.new_topic()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("plain text", "plain text"),
        ('{"text": "hello"}', "hello"),
        ('{"message": "hi"}', "hi"),
        ("[1, 2]", "[1, 2]"),
    ],
)
def test_message_text(raw, expected):
    assert relay.message_text(raw) == expected
