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
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from dotenv import load_dotenv


load_dotenv()


SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587

# Content-ID the portfolio snapshot is embedded under. The HTML body refers to
# it as <img src="cid:portfolio-snapshot">; the two must agree or the mail
# client renders a broken image.
PORTFOLIO_IMAGE_CID = "portfolio-snapshot"


def _credentials() -> tuple[str, str, str]:
    """(sender, password, recipient) from .env. Raises if any is missing."""
    sender = os.getenv("GMAIL_SENDER_EMAIL")
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    recipient = os.getenv("EMAIL_RECIPIENT")
    if not sender:
        raise RuntimeError("GMAIL_SENDER_EMAIL not set in .env")
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD not set in .env")
    if not recipient:
        raise RuntimeError("EMAIL_RECIPIENT not set in .env")
    return sender, password, recipient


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


def send_html_email_with_image(
    subject: str,
    html_body: str,
    text_body: str,
    image_path: str,
) -> None:
    """
    Send an HTML email with a PNG embedded inline in the body.

    The image is attached under PORTFOLIO_IMAGE_CID with an inline
    Content-Disposition, so `<img src="cid:portfolio-snapshot">` in
    `html_body` renders in place rather than arriving as a download.

    Structure is multipart/related wrapping a multipart/alternative body —
    the layout mail clients expect for inline images with a text fallback.

    Raises RuntimeError if credentials are missing, ValueError for non-PNG.
    """
    if not image_path.lower().endswith(".png"):
        raise ValueError(
            f"send_html_email_with_image only supports .png files; "
            f"got: {image_path!r}"
        )

    sender, password, recipient = _credentials()

    msg = MIMEMultipart("related")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient

    body_part = MIMEMultipart("alternative")
    body_part.attach(MIMEText(text_body, "plain"))
    body_part.attach(MIMEText(html_body, "html"))
    msg.attach(body_part)

    with open(image_path, "rb") as f:
        image = MIMEImage(f.read(), _subtype="png")
    image.add_header("Content-ID", f"<{PORTFOLIO_IMAGE_CID}>")
    image.add_header("Content-Disposition", "inline",
                     filename="portfolio.png")
    msg.attach(image)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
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
