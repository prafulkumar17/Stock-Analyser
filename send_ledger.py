"""One-shot: email ledger.xlsx as attachment using existing Gmail SMTP creds."""
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

sender = os.getenv("GMAIL_SENDER_EMAIL")
password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
recipient = os.getenv("EMAIL_RECIPIENT")

assert sender and password, "GMAIL_SENDER_EMAIL / GMAIL_APP_PASSWORD missing in .env"
assert recipient, "EMAIL_RECIPIENT missing in .env"

ledger = Path(__file__).parent / "ledger.xlsx"
data = ledger.read_bytes()

msg = EmailMessage()
msg["Subject"] = "Stock Research AI — ledger.xlsx"
msg["From"] = sender
msg["To"] = recipient
msg.set_content(f"Attached: {ledger.name} ({len(data):,} bytes).")
msg.add_attachment(
    data,
    maintype="application",
    subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    filename=ledger.name,
)

with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as s:
    s.starttls()
    s.login(sender, password)
    s.send_message(msg)

print(f"Sent {ledger.name} ({len(data):,} bytes) to {recipient}")
