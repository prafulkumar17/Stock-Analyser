"""Tests for the SMTP plumbing in email_sender.send_html_email()."""
from unittest.mock import patch, MagicMock

import pytest

from src.notifier.email_sender import send_html_email


def test_send_html_email_constructs_multipart(monkeypatch):
    """Verify the message is multipart/alternative with both text + html parts."""
    monkeypatch.setenv("GMAIL_SENDER_EMAIL", "sender@x.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setenv("EMAIL_RECIPIENT", "recipient@x.com")

    captured = {}

    class _FakeSMTP:
        def __init__(self, host, port, timeout=None):
            captured["host"] = host
            captured["port"] = port
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): captured["tls"] = True
        def login(self, user, pwd):
            captured["user"] = user
            captured["pwd"] = pwd
        def send_message(self, msg):
            captured["msg"] = msg

    with patch("src.notifier.email_sender.smtplib.SMTP", _FakeSMTP):
        send_html_email("Test subject", "<b>hi</b>", "hi")

    assert captured["host"] == "smtp.gmail.com"
    assert captured["port"] == 587
    assert captured["tls"] is True
    assert captured["user"] == "sender@x.com"
    # App password whitespace stripped
    assert captured["pwd"] == "abcdefghijklmnop"
    msg = captured["msg"]
    assert msg["From"] == "sender@x.com"
    assert msg["To"] == "recipient@x.com"
    assert msg["Subject"] == "Test subject"
    # Verify multipart with html + plain
    parts = msg.get_payload()
    assert len(parts) == 2
    content_types = {p.get_content_type() for p in parts}
    assert content_types == {"text/plain", "text/html"}


def test_send_html_email_strips_app_password_spaces(monkeypatch):
    """Gmail app passwords are often shown with spaces; we should accept either."""
    monkeypatch.setenv("GMAIL_SENDER_EMAIL", "sender@x.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "ab cd ef gh ij kl mn op")
    monkeypatch.setenv("EMAIL_RECIPIENT", "recipient@x.com")

    captured = {}

    class _FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def login(self, u, p): captured["pwd"] = p
        def send_message(self, m): pass

    with patch("src.notifier.email_sender.smtplib.SMTP", _FakeSMTP):
        send_html_email("S", "<b>h</b>", "h")
    assert captured["pwd"] == "abcdefghijklmnop"


def test_send_html_email_raises_if_credentials_missing(monkeypatch):
    monkeypatch.delenv("GMAIL_SENDER_EMAIL", raising=False)
    with pytest.raises(RuntimeError, match="GMAIL_SENDER_EMAIL"):
        send_html_email("S", "<b>h</b>", "h")


def test_send_email_with_attachment_raises_if_credentials_missing(monkeypatch):
    monkeypatch.delenv("GMAIL_SENDER_EMAIL", raising=False)
    with pytest.raises(RuntimeError, match="GMAIL_SENDER_EMAIL"):
        from src.notifier.email_sender import send_email_with_attachment
        send_email_with_attachment("S", "<b>h</b>", "h", "/any/path.xlsx", "file.xlsx")


def test_send_email_with_attachment_includes_xlsx(monkeypatch, tmp_path):
    """Verify attachment is encoded and included as a MIME part."""
    monkeypatch.setenv("GMAIL_SENDER_EMAIL", "sender@x.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setenv("EMAIL_RECIPIENT", "recipient@x.com")

    from openpyxl import Workbook
    xlsx_path = str(tmp_path / "report.xlsx")
    wb = Workbook(); wb.save(xlsx_path)

    captured = {}

    class _FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def login(self, u, p): pass
        def send_message(self, msg): captured["msg"] = msg

    with patch("src.notifier.email_sender.smtplib.SMTP", _FakeSMTP):
        from src.notifier.email_sender import send_email_with_attachment
        send_email_with_attachment(
            "Token Report 2026-05-15",
            "<p>See attached.</p>",
            "See attached.",
            xlsx_path,
            "token_usage_2026-05-15.xlsx",
        )

    msg = captured["msg"]
    assert msg["Subject"] == "Token Report 2026-05-15"
    parts = msg.get_payload()
    content_types = {p.get_content_type() for p in parts}
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in content_types
    xlsx_parts = [p for p in parts if p.get_content_type() == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"]
    assert len(xlsx_parts) == 1
    assert xlsx_parts[0].get_filename() == "token_usage_2026-05-15.xlsx"
