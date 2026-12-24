import pytest

from fortivpn_autoconnect.tunnel import FatalError, TransientError, classify_error

CERT_OUTPUT = """ERROR:  Gateway certificate validation failed, and the certificate digest is not in the whitelist.
ERROR:  If you trust it, rerun with:
ERROR:      --trusted-cert 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""


@pytest.mark.parametrize(
    "text,kind,fragment",
    [
        (CERT_OUTPUT, FatalError, "VPN_TRUSTED_CERT=0123456789abcdef"),
        ("sudo: a password is required", FatalError, "sudo rule"),
        ("Sorry, user alice is not allowed to execute '/x' as root", FatalError, "sudo rule"),
        ("ERROR:  Could not authenticate to gateway. Please check the password", FatalError, "Authentication"),
        ("\x1b[0;31mERROR:  Could not resolve host\x1b[0m", TransientError, "Could not resolve host"),
        ("", TransientError, "unexpectedly"),
    ],
)
def test_classify_error(text, kind, fragment):
    error = classify_error(text)
    assert isinstance(error, kind)
    assert fragment in str(error)
