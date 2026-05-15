"""One-shot: combine portfolio-view screenshots into a single PDF and email it."""
import os
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import img2pdf
from dotenv import load_dotenv

load_dotenv()

sender = os.getenv("GMAIL_SENDER_EMAIL")
password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
recipient = os.getenv("EMAIL_RECIPIENT")

assert sender and password, "GMAIL_SENDER_EMAIL / GMAIL_APP_PASSWORD missing in .env"
assert recipient, "EMAIL_RECIPIENT missing in .env"

ROOT = Path(__file__).parent

# Ordered list of (filename, human-readable label) — order = page order in PDF
SHOTS = [
    ("portfolio_1_asset_equity.png",     "Open Positions — Equity"),
    ("portfolio_2_asset_options.png",    "Open Positions — Options"),
    ("portfolio_3_asset_mf.png",         "Open Positions — Mutual Funds"),
    ("portfolio_4_asset_commodity.png",  "Open Positions — Commodity"),
    ("portfolio_5_by_sector.png",        "Open Positions — By Sector"),
    ("portfolio_6_by_tier_conflict.png", "Open Positions — By Tier × Conflict"),
    ("portfolio_7_flat_list.png",        "Open Positions — Flat List"),
]

shots = [(ROOT / f, label) for f, label in SHOTS]
missing = [str(p) for p, _ in shots if not p.exists()]
assert not missing, f"missing screenshot files: {missing}"

now = datetime.now().strftime("%Y-%m-%d %H:%M IST")

# Build the PDF — img2pdf embeds PNGs without re-encoding (lossless quality).
pdf_path = ROOT / "portfolio_snapshot.pdf"
with open(pdf_path, "wb") as f:
    f.write(img2pdf.convert([str(p) for p, _ in shots]))

pdf_size_kb = pdf_path.stat().st_size / 1024

# HTML body summarises what's in the PDF
toc = "".join(
    f"<li>{label}</li>" for _p, label in shots
)
html_body = f"""\
<html><body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
                   color:#0f172a;line-height:1.5">
<h2 style="margin:0 0 8px">Portfolio snapshot</h2>
<p style="color:#64748b;margin:0 0 16px">
  Generated {now} from <code>ledger.xlsx</code>.
</p>
<p>Single PDF with all 7 portfolio views captured at 2× density (retina quality).
Each page is a full-page screenshot, so it includes the top summary cards
(equity, today's P&amp;L, drawdown), the active view, the closed-positions
table, and the 14-day daily-equity tail.</p>
<h3 style="margin:20px 0 4px">Pages</h3>
<ol style="margin:0;padding-left:20px">{toc}</ol>
<p style="color:#64748b;margin-top:16px;font-size:12px">
  Attachment: <code>{pdf_path.name}</code> &middot; {pdf_size_kb:.0f} KB
</p>
</body></html>
"""

text_body = (
    f"Portfolio snapshot\nGenerated {now} from ledger.xlsx.\n\n"
    "Pages in attached PDF:\n"
    + "\n".join(f"  {i+1}. {label}" for i, (_p, label) in enumerate(shots))
    + f"\n\nAttachment: {pdf_path.name} ({pdf_size_kb:.0f} KB)\n"
)

msg = EmailMessage()
msg["Subject"] = f"[BRAIN] Portfolio snapshot — {now}"
msg["From"] = sender
msg["To"] = recipient
msg.set_content(text_body)
msg.add_alternative(html_body, subtype="html")

msg.add_attachment(
    pdf_path.read_bytes(),
    maintype="application",
    subtype="pdf",
    filename=pdf_path.name,
)

with smtplib.SMTP("smtp.gmail.com", 587, timeout=60) as s:
    s.starttls()
    s.login(sender, password)
    s.send_message(msg)

print(f"Sent {pdf_path.name} ({pdf_size_kb:.0f} KB, {len(shots)} pages) to {recipient}")
