import logging

import pytest

from fortivpn_autoconnect.otp import MessagesSource, extract_otp, mask

from .conftest import add_message

MARKER = "ACME OTP"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("ACME OTP : 583060 is your code. 13/12/2026, 04:16:20 B038", "583060"),
        ("ACME OTP: Your one-time password is: 482913. Do not share it. 22/12/2026, 11:15:55 B038", "482913"),
        ("ACME OTP: code 7391 22/12/2026 11:15", "7391"),
        ("ACME OTP: 12345678", "12345678"),
        ("ACME OTP: no code here 22/12/2026, 11:15:55 B038", None),
        ("Some other SMS 123456", None),
        ("Your code 111111. ACME OTP: 222222", "222222"),  # only digits after the marker count
        ("ACME OTP: 123", None),  # too short
    ],
)
def test_extract_otp(text, expected):
    assert extract_otp(text, MARKER) == expected


def test_digit_limits():
    assert extract_otp("ACME OTP: 123456", MARKER, 4, 5) is None
    assert extract_otp("ACME OTP: 12345", MARKER, 4, 5) == "12345"


def test_mask_hides_all_digits():
    masked = mask("ACME OTP: 482913 at 11:15", "482913")
    assert masked == "ACME OTP: [CODE] at ##:##"


def test_only_messages_after_prepare_are_used(messages_db):
    add_message(messages_db, text="ACME OTP: 111111")  # from an earlier attempt
    source = MessagesSource(MARKER, db=messages_db)
    assert source.available()
    source.prepare()
    assert source.fetch() is None
    add_message(messages_db, text="ACME OTP: 222222", from_me=1)  # sent by me: ignored
    assert source.fetch() is None
    add_message(messages_db, text="ACME OTP: 333333")
    assert source.fetch() == "333333"


def test_attributed_body_fallback(messages_db):
    source = MessagesSource(MARKER, db=messages_db)
    source.prepare()
    blob = b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x08NSString\x01\x94\x84\x01+\x1eACME OTP: 482913"
    add_message(messages_db, body=blob)
    assert source.fetch() == "482913"


def test_fetch_requires_prepare(messages_db):
    with pytest.raises(RuntimeError):
        MessagesSource(MARKER, db=messages_db).fetch()


def test_unreadable_database(tmp_path):
    source = MessagesSource(MARKER, db=tmp_path / "missing" / "chat.db")
    assert not source.available()
    with pytest.raises(RuntimeError):
        source.prepare()


def test_logs_never_contain_the_code(messages_db, caplog, monkeypatch):
    monkeypatch.setattr("fortivpn_autoconnect.otp.time.sleep", lambda s: None)
    caplog.set_level(logging.INFO)
    source = MessagesSource(MARKER, db=messages_db)
    source.prepare()
    add_message(messages_db, text="ACME OTP: 482913, valid until 11:15")
    assert source.wait(timeout=1) == "482913"
    add_message(messages_db, text="ACME OTP without a code, ref 998877")
    source.diagnose()
    assert "482913" not in caplog.text
    assert "998877" not in caplog.text
    assert "[CODE]" in caplog.text
