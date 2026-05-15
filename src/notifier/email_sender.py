"""
SMTP plumbing for sending HTML emails via Gmail app password.

Public functions:
- `send_html_email(subject, html_body, text_body)` — constructs a
  multipart/alternative message and sends it via Gmail's SMTP on port 587
  with STARTTLS.
- `send_email_with_attachment(subject, html_body, text_body,
  attachment_path, attachment_name)` — same as above but attaches an xlsx
  file (xlsx attachments only).

Credentials come from .env:
- GMAIL_SENDER_EMAIL
- GMAIL_APP_PASSWORD (16-char Gmail app password; whitespace stripped)
- EMAIL_RECIPIENT
"""
import os
import smtplib
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv


load_dotenv()


SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def send_html_email(subject: str, html_body: str, text_body: str) -> None:
    """
    Send a multipart/alternative email with both HTML and plain-text bodies.
    Raises RuntimeError if credentials are missing.
    """
    sender = os.getenv("GMAIL_SENDER_EMAIL")
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    recipient = os.getenv("EMAIL_RECIPIENT")

    if not sender:
        raise RuntimeError("GMAIL_SENDER_EMAIL not set in .env")
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD not set in .env")
    if not recipient:
        raise RuntimeError("EMAIL_RECIPIENT not set in .env")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(text_body, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
        s.starttls()
        s.login(sender, password)
        s.send_message(msg)


def send_email_with_attachment(
    subject: str,
    html_body: str,
    text_body: str,
    attachment_path: str,
    attachment_name: str,
) -> None:
    """
    Send an email with an inline HTML body and an xlsx attachment (xlsx only).
    Raises RuntimeError if credentials are missing.
    Raises ValueError if attachment_path does not end with '.xlsx'.
    """
    if not attachment_path.endswith(".xlsx"):
        raise ValueError(
            f"send_email_with_attachment only supports .xlsx files; "
            f"got: {attachment_path!r}"
        )

    sender = os.getenv("GMAIL_SENDER_EMAIL")
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    recipient = os.getenv("EMAIL_RECIPIENT")

    if not sender:
        raise RuntimeError("GMAIL_SENDER_EMAIL not set in .env")
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD not set in .env")
    if not recipient:
        raise RuntimeError("EMAIL_RECIPIENT not set in .env")

    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient

    body_part = MIMEMultipart("alternative")
    body_part.attach(MIMEText(text_body, "plain"))
    body_part.attach(MIMEText(html_body, "html"))
    msg.attach(body_part)

    with open(attachment_path, "rb") as f:
        data = f.read()
    attachment = MIMEBase(
        "application",
        "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    attachment.set_payload(data)
    encoders.encode_base64(attachment)
    attachment.add_header(
        "Content-Disposition", "attachment", filename=attachment_name
    )
    msg.attach(attachment)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
        s.starttls()
        s.login(sender, password)
        s.send_message(msg)
