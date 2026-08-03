"""Tests for send_html_email_with_image — inline PNG for the portfolio snapshot."""
from unittest.mock import patch

import pytest

from src.notifier.email_sender import PORTFOLIO_IMAGE_CID, send_html_email_with_image


# A 1x1 PNG. Enough to prove the bytes round-trip into the message.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c6360000002000100ffff03000006000557bfabd4000000"
    "0049454e44ae426082"
)


@pytest.fixture
def _creds(monkeypatch):
    monkeypatch.setenv("GMAIL_SENDER_EMAIL", "sender@x.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setenv("EMAIL_RECIPIENT", "recipient@x.com")


@pytest.fixture
def _png(tmp_path):
    p = tmp_path / "shot.png"
    p.write_bytes(_PNG)
    return str(p)


class _FakeSMTP:
    captured = {}

    def __init__(self, host, port, timeout=None):
        _FakeSMTP.captured["host"] = host
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def starttls(self): pass
    def login(self, u, p): pass
    def send_message(self, msg): _FakeSMTP.captured["msg"] = msg


def _send(png, html="<p>hi</p><img src='cid:%s'>" % PORTFOLIO_IMAGE_CID):
    _FakeSMTP.captured = {}
    with patch("src.notifier.email_sender.smtplib.SMTP", _FakeSMTP):
        send_html_email_with_image("Subj", html, "hi", png)
    return _FakeSMTP.captured["msg"]


def test_image_is_embedded_with_the_expected_content_id(_creds, _png):
    """The HTML references cid:<id>; a matching part must exist or the mail
    client shows a broken image."""
    msg = _send(_png)
    cids = [p.get("Content-ID") for p in msg.walk() if p.get("Content-ID")]
    assert f"<{PORTFOLIO_IMAGE_CID}>" in cids


def test_image_part_is_a_png(_creds, _png):
    msg = _send(_png)
    types = {p.get_content_type() for p in msg.walk()}
    assert "image/png" in types


def test_image_bytes_survive_the_encoding(_creds, _png):
    msg = _send(_png)
    img = next(p for p in msg.walk() if p.get_content_type() == "image/png")
    assert img.get_payload(decode=True) == _PNG


def test_message_carries_both_text_and_html_bodies(_creds, _png):
    """Plain-text fallback matters — some clients block images entirely."""
    msg = _send(_png)
    types = {p.get_content_type() for p in msg.walk()}
    assert "text/plain" in types
    assert "text/html" in types


def test_headers_are_set(_creds, _png):
    msg = _send(_png)
    assert msg["Subject"] == "Subj"
    assert msg["From"] == "sender@x.com"
    assert msg["To"] == "recipient@x.com"


def test_image_is_inline_not_a_download(_creds, _png):
    """Content-Disposition inline is what makes it render in the body."""
    msg = _send(_png)
    img = next(p for p in msg.walk() if p.get_content_type() == "image/png")
    assert "inline" in (img.get("Content-Disposition") or "")


def test_missing_credentials_raise(monkeypatch, _png):
    monkeypatch.delenv("GMAIL_SENDER_EMAIL", raising=False)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "x")
    monkeypatch.setenv("EMAIL_RECIPIENT", "r@x.com")
    with pytest.raises(RuntimeError, match="GMAIL_SENDER_EMAIL"):
        send_html_email_with_image("s", "<p>h</p>", "h", _png)


def test_non_png_is_rejected(_creds, tmp_path):
    """Mirrors send_email_with_attachment's xlsx guard — fail loudly rather
    than mislabel the MIME type."""
    bad = tmp_path / "shot.jpg"
    bad.write_bytes(_PNG)
    with pytest.raises(ValueError, match="png"):
        send_html_email_with_image("s", "<p>h</p>", "h", str(bad))
