# Email Notifier + Excel Paper-Trade Ledger — Implementation Plan (Phase 3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 3 user-facing layer: emit instant emails for high-conviction calls + daily digest, auto-create pseudo-trades for every emitted call, mark them to market daily, and write a 4-sheet Excel ledger that grades each `(tier × conflict)` cell of the brain.

**Architecture:** New `src/notifier/` package + 3 new scheduler jobs registered in Phase 2's `src/scheduler/scheduler.py`. SMTP via Gmail app password (already validated end-to-end). Excel via openpyxl with atomic temp-file writes. Position MTM via yfinance with per-day cache.

**Tech Stack:** Python 3.11+, FastAPI (existing), APScheduler (existing), SQLAlchemy (existing), `smtplib` + `email.mime` (stdlib), `openpyxl` (new), `yfinance` (existing), pytest.

**Spec:** `docs/superpowers/specs/2026-04-26-email-and-ledger-design.md`

**Builds on:** Phases 1 + 2 (`src/brain/`, `src/scheduler/`)

---

## Pre-flight notes for the implementing engineer

- Phases 1 + 2 are complete. Phase 1 produced `src/brain/` with the 8-node reasoning engine and SQLAlchemy `BrainCall`/`ActiveThesis` tables. Phase 2 produced `src/scheduler/` with APScheduler + 4 jobs + REST routes + sectors taxonomy. 116+ tests passing.
- `requirements.txt` is missing `openpyxl` — Task 1 adds it.
- `.env` already has `GMAIL_SENDER_EMAIL`, `GMAIL_APP_PASSWORD`, `EMAIL_RECIPIENT` — confirmed working via end-to-end smoke test before this plan was written.
- Use `python -m pytest` (not bare `pytest`).
- Working on `main` branch (user consent given).
- Schema migration strategy: still no Alembic. After Task 2 (which adds tables), engineer must `rm test.db && python -m src.data.database` for the dev DB to pick them up. Tests use in-memory SQLite so they aren't affected.
- Phase 1 + 2 code is untouched **except** for: 2 new tables (Task 2), 3 new jobs registered in `src/scheduler/scheduler.py:start()` (Task 9).
- Existing `tests/conftest.py` provides `in_memory_db` (with `StaticPool`, added in Phase 2 Task 7) and `patched_llm` fixtures. Reuse them.

---

## Task 1: Add openpyxl dependency

**Files:**
- Modify: `requirements.txt`

- [ ] **Step 1: Append openpyxl to requirements.txt**

Add this line at the end of `requirements.txt`:

```
# Phase 3 — Excel ledger
openpyxl
```

- [ ] **Step 2: Install + verify**

```bash
pip install -r requirements.txt
python -c "import openpyxl; print(f'openpyxl {openpyxl.__version__} ok')"
```

Expected: prints something like `openpyxl 3.1.x ok`.

- [ ] **Step 3: Commit**

```bash
git add requirements.txt
git commit -m "chore: add openpyxl dependency for Phase 3 ledger"
```

---

## Task 2: Schema — PaperTrade + EmailLog tables

**Files:**
- Modify: `src/data/database.py`
- Create: `tests/unit/test_phase3_tables.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_phase3_tables.py`:

```python
"""Verify Phase 3 schema: PaperTrade + EmailLog tables."""
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.data.database import (
    BrainCall, PaperTrade, EmailLog,
)


def _seed_brain_call(db, call_id="call-1", ticker="TCS.NS"):
    """Helper: insert a BrainCall row so PaperTrade FK has something to point at."""
    c = BrainCall(
        call_id=call_id, article_id="art-1", ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


def test_paper_trade_basic_insert(in_memory_db):
    _seed_brain_call(in_memory_db, "call-1", "TCS.NS")
    t = PaperTrade(
        trade_id="tid-1", call_id="call-1",
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
        expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t); in_memory_db.commit()

    fetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-1").one()
    assert fetched.status == "open"  # default
    assert fetched.exit_price is None


def test_paper_trade_unique_call_id(in_memory_db):
    """One pseudo-trade per brain_call enforced via UNIQUE."""
    _seed_brain_call(in_memory_db, "call-1", "TCS.NS")
    t1 = PaperTrade(
        trade_id="tid-1", call_id="call-1",
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        time_horizon_days=5, expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t1); in_memory_db.commit()

    t2 = PaperTrade(
        trade_id="tid-2", call_id="call-1",  # same call_id
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        time_horizon_days=5, expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t2)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_email_log_basic_insert(in_memory_db):
    e = EmailLog(
        email_type="instant_call", recipient="x@y.com",
        subject="[BRAIN] BUY TCS.NS", related_call_id="call-1", status="sent",
    )
    in_memory_db.add(e); in_memory_db.commit()
    assert e.id is not None
    assert e.error is None


def test_email_log_digest_date(in_memory_db):
    """Digest dedup uses digest_date column."""
    e = EmailLog(
        email_type="daily_digest", recipient="x@y.com",
        subject="[BRAIN] Daily digest 2026-04-26",
        digest_date="2026-04-26", status="sent",
    )
    in_memory_db.add(e); in_memory_db.commit()
    fetched = in_memory_db.query(EmailLog).filter_by(digest_date="2026-04-26").one()
    assert fetched.email_type == "daily_digest"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_phase3_tables.py -v
```

Expected: ImportError on `PaperTrade` and `EmailLog`.

- [ ] **Step 3: Modify src/data/database.py — verify ForeignKey is imported**

Open `src/data/database.py`. Find the SQLAlchemy import line near the top. It currently looks like this:

```python
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Text,
    Boolean, UniqueConstraint,
)
```

Add `ForeignKey` to this import:

```python
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Text,
    Boolean, UniqueConstraint, ForeignKey,
)
```

- [ ] **Step 4: Append the two new tables**

In `src/data/database.py`, after the `SchedulerJobRun` class (currently the last class in the file before `init_db()`), append:

```python
class PaperTrade(Base):
    """Pseudo-trade — one per emitted brain_call. Carries position lifecycle + P&L."""
    __tablename__ = "paper_trades"

    trade_id = Column(String, primary_key=True)
    call_id = Column(String, ForeignKey("brain_calls.call_id"),
                     unique=True, nullable=False, index=True)
    ticker = Column(String, index=True)
    direction = Column(String)                  # BUY / SELL / REVERSE
    sector = Column(String, index=True)
    tier = Column(Integer)                      # 1 / 2 / 3
    conflict_bucket = Column(String)            # Confirmed / News-only / Conflicted
    generated_by = Column(String)               # news_event / proactive

    # Sizing — fixed per design
    notional_inr = Column(Float)
    entry_price = Column(Float)
    quantity = Column(Float)
    stop_loss = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    time_horizon_days = Column(Integer)
    expires_at = Column(DateTime)

    # Lifecycle
    opened_at = Column(DateTime, default=datetime.utcnow)
    status = Column(String, default="open", index=True)
    closed_at = Column(DateTime, nullable=True)
    exit_price = Column(Float, nullable=True)
    exit_reason = Column(String, nullable=True)
    realized_pnl_inr = Column(Float, nullable=True)
    realized_pnl_pct = Column(Float, nullable=True)
    unrealized_pnl_inr = Column(Float, nullable=True)
    last_marked_at = Column(DateTime, nullable=True)
    current_price = Column(Float, nullable=True)


class EmailLog(Base):
    """Per-email audit + dedup gate."""
    __tablename__ = "email_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sent_at = Column(DateTime, default=datetime.utcnow)
    email_type = Column(String)                 # 'instant_call' | 'daily_digest'
    recipient = Column(String)
    subject = Column(String)
    related_call_id = Column(String, nullable=True, index=True)
    digest_date = Column(String, nullable=True, index=True)
    status = Column(String)                     # 'sent' | 'error'
    error = Column(Text, nullable=True)
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_phase3_tables.py -v
```

Expected: 4 passed.

- [ ] **Step 6: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: All Phase 1 + 2 + the 4 new tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/data/database.py tests/unit/test_phase3_tables.py
git commit -m "feat(notifier): add PaperTrade + EmailLog tables for Phase 3"
```

---

## Task 3: price_fetcher — daily close prices with per-day cache

**Files:**
- Create: `src/notifier/__init__.py`
- Create: `src/notifier/price_fetcher.py`
- Create: `tests/unit/test_price_fetcher.py`

- [ ] **Step 1: Create the package marker**

```bash
mkdir -p src/notifier
touch src/notifier/__init__.py
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_price_fetcher.py`:

```python
"""Tests for the price fetcher (yfinance wrapper with per-day cache)."""
from datetime import date
from unittest.mock import patch, MagicMock

import pandas as pd

from src.notifier.price_fetcher import get_close_price, _CACHE


def setup_function():
    """Clear the in-memory cache before each test."""
    _CACHE.clear()


def _fake_history(price: float):
    """Build a yfinance-shaped DataFrame with one row."""
    return pd.DataFrame({"Close": [price]})


def test_get_close_price_returns_today_close():
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("IGL.NS")
    assert price == 478.50


def test_get_close_price_caches_within_same_day():
    """Second call on same day should NOT hit yfinance again."""
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        get_close_price("IGL.NS")
        get_close_price("IGL.NS")
    assert mock_yf.call_count == 1


def test_get_close_price_returns_none_on_empty():
    """Delisted/no-data tickers return None, not exception."""
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = pd.DataFrame()
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("DELISTED.NS")
    assert price is None


def test_get_close_price_returns_none_on_exception():
    """Network failures return None, not exception (don't poison the MTM batch)."""
    with patch("src.notifier.price_fetcher.yf.Ticker",
               side_effect=RuntimeError("network down")):
        price = get_close_price("IGL.NS")
    assert price is None
```

- [ ] **Step 3: Run, confirm failure**

```bash
python -m pytest tests/unit/test_price_fetcher.py -v
```

Expected: ImportError on `src.notifier.price_fetcher`.

- [ ] **Step 4: Implement price_fetcher.py**

Write `src/notifier/price_fetcher.py`:

```python
"""
Daily-close price fetcher with per-day in-memory cache.

The cache is keyed by (ticker, today_date) so the first call on a day hits
yfinance and subsequent calls on the same day return the cached value.
This keeps yfinance traffic minimal for the daily MTM job iterating ~50
open positions.
"""
from datetime import date
from typing import Optional

import yfinance as yf


_CACHE: dict[tuple[str, date], Optional[float]] = {}


def get_close_price(ticker: str) -> Optional[float]:
    """
    Return today's close price for ticker, or None on missing data / errors.

    Cached per (ticker, today_date) — first call on a day fetches from
    yfinance, subsequent calls return the cached value.
    """
    today = date.today()
    cache_key = (ticker, today)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    price: Optional[float] = None
    try:
        hist = yf.Ticker(ticker).history(period="1d")
        if hist is not None and not hist.empty:
            price = float(hist["Close"].iloc[-1])
    except Exception as e:
        print(f"[price_fetcher] {ticker} fetch failed: {e}")
        price = None

    _CACHE[cache_key] = price
    return price
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_price_fetcher.py -v
```

Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/__init__.py src/notifier/price_fetcher.py tests/unit/test_price_fetcher.py
git commit -m "feat(notifier): add yfinance close-price fetcher with per-day cache"
```

---

## Task 4: email_sender — SMTP plumbing

**Files:**
- Create: `src/notifier/email_sender.py`
- Create: `tests/unit/test_email_sender.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_email_sender.py`:

```python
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
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_email_sender.py -v
```

Expected: ImportError on `src.notifier.email_sender`.

- [ ] **Step 3: Implement email_sender.py**

Write `src/notifier/email_sender.py`:

```python
"""
SMTP plumbing for sending HTML emails via Gmail app password.

The single public function `send_html_email(subject, html_body, text_body)`
constructs a multipart/alternative message and sends it via Gmail's SMTP
on port 587 with STARTTLS. Credentials come from .env:
- GMAIL_SENDER_EMAIL
- GMAIL_APP_PASSWORD (16-char Gmail app password; whitespace stripped)
- EMAIL_RECIPIENT
"""
import os
import smtplib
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
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_email_sender.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/email_sender.py tests/unit/test_email_sender.py
git commit -m "feat(notifier): add Gmail SMTP sender with multipart text+html"
```

---

## Task 5: email_templates — instant call + daily digest HTML

**Files:**
- Create: `src/notifier/email_templates.py`
- Create: `tests/unit/test_email_templates.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_email_templates.py`:

```python
"""Tests for email HTML/text rendering."""
import json
from datetime import datetime, date
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import (
    render_instant_call_email, render_daily_digest_email,
)


def _make_call(direction="BUY", ticker="IGL.NS", tier=1,
               conflict="Confirmed", conviction=0.85, sector="Energy"):
    return BrainCall(
        call_id="call-1", article_id="art-1", ticker=ticker, direction=direction,
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="PNG demand on crude spike.",
        tier_depth=tier, tier_conflict=conflict, conviction=conviction,
        ripple_chain_json=json.dumps([
            "Iran strikes oil tankers (event)",
            "Crude up (T1)",
            "PNG up (T2)",
        ]),
        source_news_json=json.dumps([
            {"title": "Iran strikes tankers", "url": "https://reuters.com/x",
             "source": "Reuters"}
        ]),
        per_asset_snapshot_json=json.dumps({
            "fundamental_score": 6.8, "technical_score": 7.1,
            "trend": "Bullish", "rsi": 58, "macd_signal": "Bullish crossover",
        }),
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
    )


def test_instant_call_subject_includes_key_fields():
    call = _make_call()
    subject, html, text = render_instant_call_email(call)
    assert "[BRAIN]" in subject
    assert "T1" in subject
    assert "Confirmed" in subject
    assert "BUY" in subject
    assert "IGL.NS" in subject
    assert "0.85" in subject
    assert "Energy" in subject


def test_instant_call_html_body_contains_all_sections():
    call = _make_call()
    _, html, _ = render_instant_call_email(call)
    assert "BUY" in html
    assert "IGL.NS" in html
    assert "PNG demand on crude spike" in html         # reasoning
    assert "Iran strikes oil tankers" in html          # ripple chain
    assert "Bullish crossover" in html                 # snapshot
    assert "Reuters" in html                           # source
    assert "https://reuters.com/x" in html             # source link
    # P&L levels
    assert "475-480" in html
    assert "462" in html
    assert "510" in html


def test_instant_call_plain_text_fallback_present():
    call = _make_call()
    _, _, text = render_instant_call_email(call)
    assert "BUY" in text
    assert "IGL.NS" in text
    # Plain text must NOT contain raw HTML tags
    assert "<table" not in text
    assert "<div" not in text


def test_instant_call_html_escapes_reasoning():
    """No XSS from reasoning text (LLM output) being injected verbatim."""
    call = _make_call()
    call.reasoning = "<script>alert('x')</script>"
    _, html, _ = render_instant_call_email(call)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_instant_call_color_coded_by_direction():
    buy_call = _make_call(direction="BUY")
    _, buy_html, _ = render_instant_call_email(buy_call)
    sell_call = _make_call(direction="SELL")
    _, sell_html, _ = render_instant_call_email(sell_call)
    # Green (#10b981 or similar) appears in BUY, red in SELL
    assert any(c in buy_html.lower() for c in ["#10b981", "green"])
    assert any(c in sell_html.lower() for c in ["#ef4444", "red"])


def test_daily_digest_subject_summary():
    calls = [_make_call(direction="BUY"), _make_call(direction="SELL")]
    closed_trades = []
    subject, _, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=calls, closed_trades=closed_trades,
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "[BRAIN]" in subject
    assert "Daily digest" in subject
    assert "2026-04-26" in subject
    assert "2 calls" in subject


def test_daily_digest_renders_per_cell_grid():
    """The 3x3 cell grid section should appear with counts."""
    calls = [_make_call(tier=1, conflict="Confirmed")] * 3 + \
            [_make_call(tier=2, conflict="News-only")] * 2
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=calls, closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "Tier 1" in html
    assert "Tier 2" in html
    assert "Confirmed" in html
    assert "News-only" in html


def test_daily_digest_handles_zero_calls_day():
    """Quiet days still produce a valid digest."""
    subject, html, text = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=[], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "0 calls" in subject
    assert "0" in html  # at-a-glance section still renders
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_email_templates.py -v
```

Expected: ImportError on `src.notifier.email_templates`.

- [ ] **Step 3: Implement email_templates.py**

Write `src/notifier/email_templates.py`:

```python
"""
HTML + plain-text rendering for instant call emails and daily digests.

Both use inline-styled HTML (Gmail-friendly — no external CSS, no <style>
blocks in <head>; everything goes inline on the elements).

Public API:
    render_instant_call_email(call) -> (subject, html, text)
    render_daily_digest_email(digest_date, calls, closed_trades,
                              open_positions, portfolio_equity,
                              realized_pnl_today, unrealized_pnl_total)
        -> (subject, html, text)
"""
import json
from datetime import date, datetime
from html import escape
from typing import Iterable, Optional

from src.data.database import BrainCall, PaperTrade


# ---- Color palette (Gmail-safe inline styles) ----
COLOR_BUY = "#10b981"      # green
COLOR_SELL = "#ef4444"     # red
COLOR_REVERSE = "#f59e0b"  # orange
COLOR_NEUTRAL = "#6b7280"  # gray
COLOR_BG_GLASS = "#f9fafb"


def _direction_color(direction: str) -> str:
    return {
        "BUY": COLOR_BUY, "SELL": COLOR_SELL, "REVERSE": COLOR_REVERSE,
    }.get(direction, COLOR_NEUTRAL)


def _direction_emoji(direction: str) -> str:
    return {"BUY": "🟢", "SELL": "🔴", "REVERSE": "🟠"}.get(direction, "⚪")


# ============== INSTANT CALL EMAIL ==============

def render_instant_call_email(call: BrainCall) -> tuple[str, str, str]:
    """Build (subject, html_body, text_body) for an instant call notification."""
    tier_str = f"T{call.tier_depth}"
    subject = (
        f"[BRAIN] {tier_str}/{call.tier_conflict} {call.direction} "
        f"{call.ticker} · {call.conviction:.2f} conv · {call.sector or 'Other'}"
    )

    color = _direction_color(call.direction)
    emoji = _direction_emoji(call.direction)

    ripple_chain = json.loads(call.ripple_chain_json or "[]")
    sources = json.loads(call.source_news_json or "[]")
    snapshot = json.loads(call.per_asset_snapshot_json or "{}")

    # Build sources HTML
    sources_html = "".join(
        f'<li>{escape(s.get("source", ""))}: '
        f'<a href="{escape(s.get("url", ""))}">{escape(s.get("title", ""))}</a></li>'
        for s in sources
    )
    ripple_html = "".join(
        f"<li>{escape(item)}</li>" for item in ripple_chain
    )

    html = f"""
    <html><body style="font-family: -apple-system, sans-serif; color: #111;
                       max-width: 640px;">
      <table style="border-collapse: collapse; width: 100%;
                    border: 1px solid #e5e7eb; border-radius: 8px;
                    overflow: hidden;">
        <tr><td style="background: {color}; color: white; padding: 16px;
                       font-size: 18px; font-weight: 600;">
          {emoji} {escape(call.direction)} {escape(call.ticker)}
          <span style="float: right; font-weight: normal;">
            Sector: {escape(call.sector or 'Other')}
          </span>
        </td></tr>
        <tr><td style="padding: 12px 16px; background: {COLOR_BG_GLASS};">
          <span style="background: #e0e7ff; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">Tier {call.tier_depth}</span>
          <span style="background: #d1fae5; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">{escape(call.tier_conflict)}</span>
          <span style="background: #fef3c7; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">Conviction {call.conviction:.2f}</span>
        </td></tr>
        <tr><td style="padding: 16px;">
          <table style="width: 100%; border-collapse: collapse;">
            <tr>
              <td style="padding: 4px 0;"><b>Entry:</b></td>
              <td>{escape(call.entry_price or 'market')}</td>
              <td style="padding: 4px 0;"><b>Window:</b></td>
              <td>{escape(call.entry_window or '')}</td>
            </tr>
            <tr>
              <td style="padding: 4px 0;"><b>Stop loss:</b></td>
              <td>{call.stop_loss if call.stop_loss is not None else 'n/a'}</td>
              <td style="padding: 4px 0;"><b>Target:</b></td>
              <td>{call.target_price if call.target_price is not None else 'n/a'}</td>
            </tr>
            <tr>
              <td style="padding: 4px 0;"><b>Time horizon:</b></td>
              <td colspan="3">{call.time_horizon_days} days</td>
            </tr>
          </table>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Reasoning</h4>
          <p style="margin: 0;">{escape(call.reasoning or '')}</p>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Ripple chain</h4>
          <ul style="margin: 0; padding-left: 20px;">{ripple_html}</ul>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Snapshot at call time</h4>
          <p style="margin: 0; font-size: 13px;">
            Fundamental: {snapshot.get('fundamental_score', 'n/a')}/10 ·
            Technical: {snapshot.get('technical_score', 'n/a')}/10 ·
            Trend: {escape(str(snapshot.get('trend', 'n/a')))} ·
            RSI: {snapshot.get('rsi', 'n/a')} ·
            MACD: {escape(str(snapshot.get('macd_signal', 'n/a')))}
          </p>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Source articles</h4>
          <ul style="margin: 0; padding-left: 20px;">{sources_html}</ul>
        </td></tr>
        <tr><td style="padding: 8px 16px; background: #f3f4f6;
                       font-size: 11px; color: #6b7280;">
          Stock Brain — call_id: {call.call_id[:8]}
        </td></tr>
      </table>
    </body></html>
    """

    # Plain-text fallback
    sources_txt = "\n".join(
        f"  - {s.get('source', '')}: {s.get('title', '')} ({s.get('url', '')})"
        for s in sources
    )
    ripple_txt = "\n".join(f"  - {item}" for item in ripple_chain)
    text = f"""
{emoji} {call.direction} {call.ticker}    Sector: {call.sector or 'Other'}
Tier {call.tier_depth} · {call.tier_conflict} · Conviction {call.conviction:.2f}

Entry:        {call.entry_price or 'market'}    Window: {call.entry_window or ''}
Stop loss:    {call.stop_loss if call.stop_loss is not None else 'n/a'}
Target:       {call.target_price if call.target_price is not None else 'n/a'}
Time horizon: {call.time_horizon_days} days

Reasoning:
{call.reasoning or ''}

Ripple chain:
{ripple_txt}

Snapshot at call time:
  Fundamental: {snapshot.get('fundamental_score', 'n/a')}/10
  Technical:   {snapshot.get('technical_score', 'n/a')}/10
  Trend: {snapshot.get('trend', 'n/a')} · RSI: {snapshot.get('rsi', 'n/a')} · MACD: {snapshot.get('macd_signal', 'n/a')}

Source articles:
{sources_txt}

— Stock Brain (call_id: {call.call_id[:8]})
""".strip()

    return subject, html, text


# ============== DAILY DIGEST EMAIL ==============

def _build_cell_grid(calls: Iterable[BrainCall]) -> dict:
    """Count calls per (tier, conflict) cell. Returns dict[(tier, conflict)] = count."""
    grid: dict[tuple[int, str], int] = {}
    for c in calls:
        key = (c.tier_depth, c.tier_conflict)
        grid[key] = grid.get(key, 0) + 1
    return grid


def render_daily_digest_email(
    digest_date: date,
    calls: list[BrainCall],
    closed_trades: list[PaperTrade],
    open_positions: list[PaperTrade],
    portfolio_equity: float,
    realized_pnl_today: float,
    unrealized_pnl_total: float,
) -> tuple[str, str, str]:
    """Build (subject, html_body, text_body) for the daily digest."""
    n_calls = len(calls)
    n_buy = sum(1 for c in calls if c.direction == "BUY")
    n_sell = sum(1 for c in calls if c.direction == "SELL")
    n_reverse = sum(1 for c in calls if c.direction == "REVERSE")
    n_closed = len(closed_trades)

    subject = (
        f"[BRAIN] Daily digest · {digest_date.isoformat()} · "
        f"{n_calls} calls · {n_closed} closed · "
        f"P&L {realized_pnl_today:+,.0f} ₹"
    )

    # Per-cell grid
    grid = _build_cell_grid(calls)
    cell_rows_html = ""
    for tier_n, tier_label in [(1, "Tier 1 Direct"), (2, "Tier 2 Lateral"), (3, "Tier 3 Speculative")]:
        cells = [grid.get((tier_n, c), 0) for c in ("Confirmed", "News-only", "Conflicted")]
        cell_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{tier_label}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[0]}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[1]}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[2]}</td></tr>"
        )

    # Closed trades summary
    closed_rows_html = ""
    for t in closed_trades:
        pnl_color = COLOR_BUY if (t.realized_pnl_inr or 0) >= 0 else COLOR_SELL
        closed_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{escape(t.ticker)}</td>"
            f"<td style='padding: 4px 8px;'>{escape(t.direction)}</td>"
            f"<td style='padding: 4px 8px; text-align: right;'>{t.entry_price:.2f}</td>"
            f"<td style='padding: 4px 8px; text-align: right;'>{t.exit_price:.2f}</td>"
            f"<td style='padding: 4px 8px; text-align: right; color: {pnl_color};'>"
            f"{t.realized_pnl_pct:+.2%}</td>"
            f"<td style='padding: 4px 8px; text-align: right; color: {pnl_color};'>"
            f"{t.realized_pnl_inr:+,.0f} ₹</td>"
            f"<td style='padding: 4px 8px; color: #6b7280;'>{escape(t.exit_reason or '')}</td>"
            f"</tr>"
        )

    html = f"""
    <html><body style="font-family: -apple-system, sans-serif; color: #111;
                       max-width: 720px;">
      <h2 style="margin: 0 0 16px;">Stock Brain — Daily Digest</h2>
      <p style="color: #6b7280; margin: 0 0 24px;">{digest_date.strftime('%a %d %b %Y')}</p>

      <h3>Today at a glance</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px;">
        <tr><td style="padding: 4px 16px 4px 0;">Calls emitted today:</td>
            <td><b>{n_calls}</b> ({n_buy} BUY · {n_sell} SELL · {n_reverse} REVERSE)</td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Pseudo-trades closed today:</td>
            <td><b>{n_closed}</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Realized P&L today:</td>
            <td style="color: {COLOR_BUY if realized_pnl_today >= 0 else COLOR_SELL};">
              <b>{realized_pnl_today:+,.0f} ₹</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Unrealized P&L on opens:</td>
            <td style="color: {COLOR_BUY if unrealized_pnl_total >= 0 else COLOR_SELL};">
              <b>{unrealized_pnl_total:+,.0f} ₹</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Portfolio equity:</td>
            <td><b>{portfolio_equity:,.0f} ₹</b></td></tr>
      </table>

      <h3>Calls by cell (today)</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px;">
        <tr><th></th><th style="padding: 4px 8px;">Confirmed</th>
            <th style="padding: 4px 8px;">News-only</th>
            <th style="padding: 4px 8px;">Conflicted</th></tr>
        {cell_rows_html}
      </table>

      <h3>Closed today</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Ticker</th>
          <th style="padding: 4px 8px;">Dir</th>
          <th style="padding: 4px 8px;">Entry</th>
          <th style="padding: 4px 8px;">Exit</th>
          <th style="padding: 4px 8px;">P&L %</th>
          <th style="padding: 4px 8px;">P&L ₹</th>
          <th style="padding: 4px 8px;">Reason</th>
        </tr>
        {closed_rows_html or "<tr><td colspan='7' style='padding: 8px; color: #6b7280;'>None.</td></tr>"}
      </table>

      <p style="font-size: 11px; color: #6b7280; margin-top: 24px;">
        Full ledger: ./ledger.xlsx (4 sheets) · Run log: GET /scheduler/runs
      </p>
    </body></html>
    """

    # Plain-text fallback
    cell_lines = []
    for tier_n, tier_label in [(1, "Tier 1 Direct"), (2, "Tier 2 Lateral"), (3, "Tier 3 Speculative")]:
        cells = [grid.get((tier_n, c), 0) for c in ("Confirmed", "News-only", "Conflicted")]
        cell_lines.append(f"  {tier_label:<22} {cells[0]:>3} {cells[1]:>3} {cells[2]:>3}")
    cell_grid_txt = "\n".join(cell_lines)

    closed_txt = "\n".join(
        f"  {t.ticker:<12} {t.direction:<5} {t.entry_price:>8.2f} -> "
        f"{t.exit_price:>8.2f} {t.realized_pnl_pct:+7.2%} {t.realized_pnl_inr:+8,.0f} ₹  "
        f"{t.exit_reason or ''}"
        for t in closed_trades
    )

    text = f"""
Stock Brain — Daily Digest                {digest_date.strftime('%a %d %b %Y')}
================================================================

TODAY AT A GLANCE
  Calls emitted today:      {n_calls} ({n_buy} BUY · {n_sell} SELL · {n_reverse} REVERSE)
  Pseudo-trades closed:     {n_closed}
  Realized P&L today:       {realized_pnl_today:+,.0f} ₹
  Unrealized P&L on opens:  {unrealized_pnl_total:+,.0f} ₹
  Portfolio equity:         {portfolio_equity:,.0f} ₹

CALLS BY CELL (today)
                         Confirmed  News-only  Conflicted
{cell_grid_txt}

CLOSED TODAY
{closed_txt or '  None.'}

================================================================
Full ledger: ./ledger.xlsx
""".strip()

    return subject, html, text
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_email_templates.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/email_templates.py tests/unit/test_email_templates.py
git commit -m "feat(notifier): add HTML+text rendering for instant calls and daily digest"
```

---

## Task 6: ledger — PaperTradeLedger business logic

**Files:**
- Create: `src/notifier/ledger.py`
- Create: `tests/unit/test_ledger.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_ledger.py`:

```python
"""Tests for PaperTradeLedger — open/close/MTM logic."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger import (
    PaperTradeLedger, TRADE_SIZE_INR,
)


def _seed_call(db, call_id="c1", ticker="TCS.NS", direction="BUY",
               stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
               tier=1, conflict="Confirmed", sector="IT"):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="market", entry_window="now", stop_loss=stop_loss,
        target_price=target_price, time_horizon_days=time_horizon_days,
        reasoning="r", tier_depth=tier, tier_conflict=conflict, conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


def test_open_trade_creates_paper_trade_row(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade.call_id == "c1"
    assert trade.ticker == "TCS.NS"
    assert trade.direction == "BUY"
    assert trade.notional_inr == TRADE_SIZE_INR
    assert trade.entry_price == 3800.0
    assert trade.quantity == TRADE_SIZE_INR / 3800.0
    assert trade.tier == 1
    assert trade.conflict_bucket == "Confirmed"
    assert trade.sector == "IT"
    assert trade.status == "open"


def test_open_trade_idempotent_on_duplicate_call(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    t1 = ledger.open_trade(call, current_price=3800.0)
    t2 = ledger.open_trade(call, current_price=3800.0)
    assert t1.trade_id == t2.trade_id  # same trade returned, not duplicate


def test_evaluate_exit_target_hit_for_buy(in_memory_db):
    call = _seed_call(in_memory_db, target_price=3900.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3920.0)

    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 3900.0  # closed AT the target, not at 3920
    assert trade.exit_reason == "closed_target"
    # P&L = (3900 - 3800) * (10000 / 3800) = 263.16
    assert trade.realized_pnl_inr == pytest.approx(263.16, rel=0.01)


def test_evaluate_exit_stop_hit_for_buy(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3680.0)

    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 3700.0
    # P&L = (3700 - 3800) * qty = negative
    assert trade.realized_pnl_inr < 0


def test_evaluate_exit_no_trigger(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=3700.0, target_price=3900.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3850.0)

    assert closed is False
    assert trade.status == "open"
    # MTM updated
    assert trade.current_price == 3850.0
    assert trade.unrealized_pnl_inr > 0  # 3850 > 3800 entry on BUY


def test_evaluate_exit_time_expired(in_memory_db):
    call = _seed_call(in_memory_db, time_horizon_days=5)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    # Force expires_at to be in the past
    trade.expires_at = datetime.utcnow() - timedelta(days=1)
    in_memory_db.commit()

    closed = ledger.evaluate_exit(trade, current_price=3850.0)

    assert closed is True
    assert trade.status == "closed_time"
    assert trade.exit_price == 3850.0  # close at current
    # Small profit since 3850 > 3800 entry
    assert trade.realized_pnl_inr > 0


def test_evaluate_exit_sell_position_target(in_memory_db):
    """SELL: target_price < entry_price; trigger when current_price <= target."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3680.0)

    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 3700.0
    # SELL profit: (entry - exit) * qty
    assert trade.realized_pnl_inr > 0


def test_evaluate_exit_sell_position_stop(in_memory_db):
    """SELL: stop_loss > entry_price; trigger when current_price >= stop."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3920.0)

    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 3900.0
    assert trade.realized_pnl_inr < 0  # loss on SELL when price rose


def test_evaluate_exit_no_levels_only_time_exit(in_memory_db):
    """Trade with stop=None and target=None — only time exit applies."""
    call = _seed_call(in_memory_db, stop_loss=None, target_price=None)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)
    # Even with extreme price, no stop/target means no early close
    closed = ledger.evaluate_exit(trade, current_price=10000.0)
    assert closed is False


def test_close_trade_for_reverse(in_memory_db):
    """REVERSE call from brain triggers immediate close at current price."""
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    ledger.close_for_reverse(trade, current_price=3850.0)

    assert trade.status == "closed_reverse"
    assert trade.exit_price == 3850.0
    assert trade.exit_reason == "closed_reverse"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_ledger.py -v
```

Expected: ImportError on `src.notifier.ledger`.

- [ ] **Step 3: Implement ledger.py**

Write `src/notifier/ledger.py`:

```python
"""
PaperTradeLedger — open/close/mark-to-market business logic for pseudo-trades.

This is the pure-business-logic core. The scheduler jobs orchestrate it but
this module knows nothing about scheduling, emails, or Excel — only about
pseudo-trade lifecycle.

Key invariants:
- One PaperTrade per BrainCall (UNIQUE constraint on call_id)
- Fixed sizing: TRADE_SIZE_INR per trade (₹10K)
- Quantity = notional / entry_price (fractional shares allowed in paper trading)
- Exit prices: stop hit -> close AT stop, target hit -> close AT target,
               time expired or REVERSE -> close at current price
"""
import os
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.data.database import BrainCall, PaperTrade


TRADE_SIZE_INR = float(os.getenv("LEDGER_TRADE_SIZE_INR", "10000"))
STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))


class PaperTradeLedger:
    """Open/close/mark pseudo-trades against a SQLAlchemy session."""

    def __init__(self, db: Session):
        self.db = db

    # ---------- Open ----------

    def open_trade(self, call: BrainCall, current_price: float) -> PaperTrade:
        """
        Create a paper-trade for the given call, sized at TRADE_SIZE_INR.
        Idempotent on call_id — returns existing trade if already opened.
        """
        existing = (self.db.query(PaperTrade)
                       .filter_by(call_id=call.call_id).first())
        if existing is not None:
            return existing

        quantity = TRADE_SIZE_INR / current_price if current_price > 0 else 0.0
        expires_at = (datetime.utcnow()
                      + timedelta(days=call.time_horizon_days or 5))
        trade = PaperTrade(
            trade_id=uuid4().hex,
            call_id=call.call_id,
            ticker=call.ticker,
            direction=call.direction,
            sector=call.sector,
            tier=call.tier_depth,
            conflict_bucket=call.tier_conflict,
            generated_by=call.generated_by,
            notional_inr=TRADE_SIZE_INR,
            entry_price=current_price,
            quantity=quantity,
            stop_loss=call.stop_loss,
            target_price=call.target_price,
            time_horizon_days=call.time_horizon_days,
            expires_at=expires_at,
            opened_at=datetime.utcnow(),
            status="open",
            current_price=current_price,
            unrealized_pnl_inr=0.0,
        )
        self.db.add(trade)
        self.db.commit()
        return trade

    # ---------- Exit evaluation ----------

    def evaluate_exit(self, trade: PaperTrade, current_price: float) -> bool:
        """
        Evaluate exit triggers for an open trade. Returns True if closed.

        Trigger order: target hit -> stop hit -> time expired.
        Updates MTM if no trigger fires.
        """
        if trade.status != "open":
            return False

        # 1. Target hit (close AT target — optimistic execution per spec)
        if trade.target_price is not None:
            if (trade.direction == "BUY" and current_price >= trade.target_price) or \
               (trade.direction == "SELL" and current_price <= trade.target_price):
                self._close(trade, exit_price=trade.target_price,
                            reason="closed_target")
                return True

        # 2. Stop hit
        if trade.stop_loss is not None:
            if (trade.direction == "BUY" and current_price <= trade.stop_loss) or \
               (trade.direction == "SELL" and current_price >= trade.stop_loss):
                self._close(trade, exit_price=trade.stop_loss, reason="closed_stop")
                return True

        # 3. Time expired
        if trade.expires_at is not None and datetime.utcnow() >= trade.expires_at:
            self._close(trade, exit_price=current_price, reason="closed_time")
            return True

        # No exit — just MTM
        self._mark(trade, current_price)
        return False

    def close_for_reverse(self, trade: PaperTrade, current_price: float) -> None:
        """Close a trade because the brain emitted a REVERSE call on its asset."""
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price, reason="closed_reverse")

    # ---------- Internal ----------

    def _pnl_inr(self, direction: str, entry: float, exit_p: float, qty: float) -> float:
        """P&L in INR. BUY profit when exit > entry; SELL profit when exit < entry."""
        if direction == "BUY":
            return (exit_p - entry) * qty
        return (entry - exit_p) * qty  # SELL or REVERSE

    def _close(self, trade: PaperTrade, exit_price: float, reason: str) -> None:
        pnl = self._pnl_inr(trade.direction, trade.entry_price, exit_price,
                            trade.quantity)
        trade.status = reason
        trade.exit_reason = reason
        trade.exit_price = exit_price
        trade.closed_at = datetime.utcnow()
        trade.realized_pnl_inr = pnl
        trade.realized_pnl_pct = pnl / trade.notional_inr if trade.notional_inr else 0.0
        trade.current_price = exit_price
        trade.unrealized_pnl_inr = None
        self.db.commit()

    def _mark(self, trade: PaperTrade, current_price: float) -> None:
        pnl = self._pnl_inr(trade.direction, trade.entry_price, current_price,
                            trade.quantity)
        trade.current_price = current_price
        trade.unrealized_pnl_inr = pnl
        trade.last_marked_at = datetime.utcnow()
        self.db.commit()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_ledger.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/ledger.py tests/unit/test_ledger.py
git commit -m "feat(notifier): add PaperTradeLedger with open/close/MTM logic"
```

---

## Task 7: ledger_writer — openpyxl 4-sheet workbook

**Files:**
- Create: `src/notifier/ledger_writer.py`
- Create: `tests/unit/test_ledger_writer.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_ledger_writer.py`:

```python
"""Tests for the openpyxl 4-sheet ledger writer."""
from datetime import datetime, timedelta, date
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(c); db.commit()


def _open_trade(db, trade_id, call_id, ticker="TCS.NS", direction="BUY",
                tier=1, conflict="Confirmed", entry=100.0):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker=ticker, direction=direction,
        sector="IT", tier=tier, conflict_bucket=conflict, generated_by="news_event",
        notional_inr=10000.0, entry_price=entry, quantity=100.0,
        stop_loss=90.0, target_price=110.0, time_horizon_days=5,
        expires_at=datetime.utcnow() + timedelta(days=5),
        opened_at=datetime.utcnow(), status="open",
        current_price=105.0, unrealized_pnl_inr=500.0,
    )
    db.add(t); db.commit()
    return t


def _closed_trade(db, trade_id, call_id, pnl=200.0, reason="closed_target"):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker="INFY.NS", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=1500.0, quantity=6.67,
        stop_loss=1450.0, target_price=1530.0, time_horizon_days=5,
        expires_at=datetime.utcnow() - timedelta(days=1),
        opened_at=datetime.utcnow() - timedelta(days=2),
        status=reason, exit_reason=reason, closed_at=datetime.utcnow(),
        exit_price=1530.0, realized_pnl_inr=pnl, realized_pnl_pct=pnl / 10000.0,
        current_price=1530.0,
    )
    db.add(t); db.commit()
    return t


def test_writer_creates_4_sheets(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _open_trade(in_memory_db, "t1", "c1")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    assert wb.sheetnames == [
        "Open Positions", "Closed Positions", "Per-Cell Summary", "Daily Equity Curve",
    ]


def test_open_positions_sheet_has_correct_headers(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Open Positions"][1]]
    assert "trade_id" in headers
    assert "ticker" in headers
    assert "direction" in headers
    assert "entry_price" in headers
    assert "current_price" in headers
    assert "unrealized_pnl_inr" in headers
    assert "days_open" in headers


def test_open_positions_sheet_lists_open_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _open_trade(in_memory_db, "t1", "c1", ticker="TCS.NS")
    _seed_brain_call(in_memory_db, "c2")
    _open_trade(in_memory_db, "t2", "c2", ticker="INFY.NS")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["Open Positions"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 2 data rows
    assert len(rows) == 3
    tickers_in_data = {r[2] for r in rows[1:]}  # column 3 is ticker
    assert tickers_in_data == {"TCS.NS", "INFY.NS"}


def test_closed_positions_sheet_lists_closed_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _closed_trade(in_memory_db, "t1", "c1", pnl=200.0)

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Closed Positions"].iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 closed trade
    headers = rows[0]
    assert "exit_price" in headers
    assert "exit_reason" in headers
    assert "realized_pnl_inr" in headers


def test_per_cell_summary_has_9_cells_plus_all(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    # Header + 9 cells + 1 ALL row = 11
    assert len(rows) == 11
    cell_names = [r[0] for r in rows[1:]]
    assert "T1/Confirmed" in cell_names
    assert "T2/News-only" in cell_names
    assert "T3/Conflicted" in cell_names
    assert "ALL" in cell_names


def test_atomic_write_uses_temp_then_rename(in_memory_db, tmp_path, monkeypatch):
    """Verify the writer goes via .tmp file then os.replace."""
    out = tmp_path / "ledger.xlsx"

    real_replace = __import__("os").replace
    seen = {}

    def _wrapped(src, dst):
        seen["src"] = src
        seen["dst"] = dst
        real_replace(src, dst)

    monkeypatch.setattr("os.replace", _wrapped)
    write_ledger_workbook(in_memory_db, str(out))

    assert seen["src"].endswith(".tmp")
    assert seen["dst"] == str(out)
    assert out.exists()
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_ledger_writer.py -v
```

Expected: ImportError on `src.notifier.ledger_writer`.

- [ ] **Step 3: Implement ledger_writer.py**

Write `src/notifier/ledger_writer.py`:

```python
"""
openpyxl writer for the 4-sheet paper-trade ledger workbook.

Atomic write: writes to <path>.tmp first, then os.replace() to <path>.
This means the file is never half-written even if Excel has it open.

Sheets, in tab order:
1. Open Positions       — one row per open trade
2. Closed Positions     — one row per closed trade
3. Per-Cell Summary     — 9 cells of (tier × conflict) grid + ALL
4. Daily Equity Curve   — one row per day
"""
import os
from datetime import datetime, date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.data.database import PaperTrade
from src.notifier.ledger import STARTING_CAPITAL_INR


OPEN_HEADERS = [
    "trade_id", "call_id", "ticker", "direction", "sector", "tier", "conflict",
    "generated_by", "opened_at", "entry_price", "quantity", "notional_inr",
    "stop_loss", "target_price", "time_horizon_days", "expires_at",
    "current_price", "unrealized_pnl_inr", "unrealized_pnl_pct", "days_open",
]

CLOSED_HEADERS = OPEN_HEADERS[:18] + [
    "closed_at", "exit_price", "exit_reason",
    "realized_pnl_inr", "realized_pnl_pct", "holding_days",
]

CELL_HEADERS = [
    "cell", "total_trades", "open", "closed", "wins", "losses",
    "win_rate", "avg_winner_pct", "avg_loser_pct", "expectancy_pct",
    "total_realized_inr", "best_trade_pct", "worst_trade_pct",
]

EQUITY_HEADERS = [
    "date", "realized_pnl_today", "unrealized_pnl_total", "cash_inr",
    "open_positions_mtm", "portfolio_equity", "pct_return_today",
    "cumulative_return", "drawdown_from_peak",
]

GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
BOLD = Font(bold=True)
BOLD_STRIKE = Font(bold=True, strike=True)


def write_ledger_workbook(db: Session, path: str) -> None:
    """Build the workbook in memory then atomically replace the target file."""
    wb = Workbook()
    # Remove the default sheet
    wb.remove(wb.active)

    _write_open_sheet(wb, db)
    _write_closed_sheet(wb, db)
    _write_per_cell_sheet(wb, db)
    _write_equity_sheet(wb, db)

    tmp = path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, path)


def _write_open_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Open Positions")
    for col, h in enumerate(OPEN_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter_by(status="open")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        unrealized_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                          if t.notional_inr else 0.0)
        days_open = (now - t.opened_at).days if t.opened_at else 0
        values = [
            t.trade_id[:8], t.call_id[:8], t.ticker, t.direction, t.sector,
            t.tier, t.conflict_bucket, t.generated_by,
            t.opened_at, t.entry_price, t.quantity, t.notional_inr,
            t.stop_loss, t.target_price, t.time_horizon_days, t.expires_at,
            t.current_price, t.unrealized_pnl_inr, unrealized_pct, days_open,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)


def _write_closed_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Closed Positions")
    for col, h in enumerate(CLOSED_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.status != "open")
              .order_by(desc(PaperTrade.closed_at))
              .all())

    for i, t in enumerate(rows, 2):
        unrealized_pct = 0.0  # closed has no unrealized
        days_open = (t.closed_at - t.opened_at).days if t.opened_at and t.closed_at else 0
        holding_days = days_open
        values = [
            t.trade_id[:8], t.call_id[:8], t.ticker, t.direction, t.sector,
            t.tier, t.conflict_bucket, t.generated_by,
            t.opened_at, t.entry_price, t.quantity, t.notional_inr,
            t.stop_loss, t.target_price, t.time_horizon_days, t.expires_at,
            t.current_price, t.unrealized_pnl_inr, unrealized_pct,
            t.closed_at, t.exit_price, t.exit_reason,
            t.realized_pnl_inr, t.realized_pnl_pct, holding_days,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)


def _write_per_cell_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Per-Cell Summary")
    for col, h in enumerate(CELL_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    cells = []
    for tier in (1, 2, 3):
        for conflict in ("Confirmed", "News-only", "Conflicted"):
            cells.append((f"T{tier}/{conflict}", tier, conflict))
    cells.append(("ALL", None, None))

    # Compute stats per cell, track best/worst expectancy for highlighting
    cell_stats = []
    best_idx = -1
    worst_idx = -1
    best_exp = float("-inf")
    worst_exp = float("inf")

    for idx, (label, tier, conflict) in enumerate(cells):
        q = db.query(PaperTrade)
        if tier is not None:
            q = q.filter(PaperTrade.tier == tier,
                         PaperTrade.conflict_bucket == conflict)
        trades = q.all()

        total = len(trades)
        opens = sum(1 for t in trades if t.status == "open")
        closed = [t for t in trades if t.status != "open"]
        wins = [t for t in closed if (t.realized_pnl_inr or 0) > 0]
        losses = [t for t in closed if (t.realized_pnl_inr or 0) <= 0]

        n_closed = len(closed)
        win_rate = len(wins) / n_closed if n_closed else 0.0
        avg_winner = (sum((t.realized_pnl_pct or 0) for t in wins) / len(wins)
                      if wins else 0.0)
        avg_loser = (sum((t.realized_pnl_pct or 0) for t in losses) / len(losses)
                     if losses else 0.0)
        expectancy = win_rate * avg_winner + (1 - win_rate) * avg_loser
        total_pnl = sum((t.realized_pnl_inr or 0) for t in closed)
        best = max((t.realized_pnl_pct or 0) for t in closed) if closed else 0.0
        worst = min((t.realized_pnl_pct or 0) for t in closed) if closed else 0.0

        cell_stats.append({
            "label": label, "total": total, "open": opens,
            "closed": n_closed, "wins": len(wins), "losses": len(losses),
            "win_rate": win_rate, "avg_winner": avg_winner,
            "avg_loser": avg_loser, "expectancy": expectancy,
            "total_pnl": total_pnl, "best": best, "worst": worst,
        })

        # Track best/worst (excluding ALL row)
        if label != "ALL" and n_closed > 0:
            if expectancy > best_exp:
                best_exp = expectancy
                best_idx = idx
            if expectancy < worst_exp:
                worst_exp = expectancy
                worst_idx = idx

    for i, s in enumerate(cell_stats, 2):
        values = [
            s["label"], s["total"], s["open"], s["closed"],
            s["wins"], s["losses"], s["win_rate"],
            s["avg_winner"], s["avg_loser"], s["expectancy"],
            s["total_pnl"], s["best"], s["worst"],
        ]
        for col, v in enumerate(values, 1):
            cell = ws.cell(row=i, column=col, value=v)
            # Conditional formatting on expectancy column
            if col == 10:  # expectancy_pct column
                if s["expectancy"] > 0:
                    cell.fill = GREEN_FILL
                elif s["expectancy"] < 0:
                    cell.fill = RED_FILL
        # Highlight best/worst rows in the cell label column
        if (i - 2) == best_idx:
            ws.cell(row=i, column=1).font = BOLD
        elif (i - 2) == worst_idx:
            ws.cell(row=i, column=1).font = BOLD_STRIKE


def _write_equity_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Daily Equity Curve")
    for col, h in enumerate(EQUITY_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    # Rebuild equity curve from all trades
    all_trades = db.query(PaperTrade).order_by(PaperTrade.opened_at).all()
    if not all_trades:
        return

    inception_date = min(t.opened_at for t in all_trades).date()
    today = date.today()

    cash = STARTING_CAPITAL_INR
    peak = STARTING_CAPITAL_INR
    prev_equity = STARTING_CAPITAL_INR
    cumulative_realized = 0.0

    cur = inception_date
    row = 2
    while cur <= today:
        # Realized P&L from trades closed ON this date
        closed_today = [t for t in all_trades
                        if t.closed_at and t.closed_at.date() == cur]
        realized_today = sum((t.realized_pnl_inr or 0) for t in closed_today)
        cumulative_realized += realized_today

        # Open positions as of end of `cur`
        open_as_of_cur = [
            t for t in all_trades
            if t.opened_at and t.opened_at.date() <= cur and not (
                t.closed_at and t.closed_at.date() <= cur
            )
        ]
        # MTM uses last_marked_at if before/on cur, else entry_price
        unrealized = sum((t.unrealized_pnl_inr or 0) for t in open_as_of_cur)
        open_mtm = sum(t.notional_inr for t in open_as_of_cur) + unrealized

        # Cash balance: starting + cumulative realized − notional currently
        # tied up in open positions
        cash = STARTING_CAPITAL_INR + cumulative_realized - sum(
            t.notional_inr for t in open_as_of_cur
        )
        equity = cash + open_mtm

        pct_return_today = ((equity - prev_equity) / prev_equity
                            if prev_equity > 0 else 0.0)
        cumulative_return = (equity - STARTING_CAPITAL_INR) / STARTING_CAPITAL_INR
        peak = max(peak, equity)
        drawdown = (equity - peak) / peak if peak > 0 else 0.0

        ws.cell(row=row, column=1, value=cur)
        ws.cell(row=row, column=2, value=realized_today)
        ws.cell(row=row, column=3, value=unrealized)
        ws.cell(row=row, column=4, value=cash)
        ws.cell(row=row, column=5, value=open_mtm)
        ws.cell(row=row, column=6, value=equity)
        ws.cell(row=row, column=7, value=pct_return_today)
        ws.cell(row=row, column=8, value=cumulative_return)
        ws.cell(row=row, column=9, value=drawdown)

        prev_equity = equity
        cur = cur + timedelta(days=1)
        row += 1
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_ledger_writer.py -v
```

Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/ledger_writer.py tests/unit/test_ledger_writer.py
git commit -m "feat(notifier): add openpyxl 4-sheet ledger writer with atomic replace"
```

---

## Task 8: instant_emit_job

**Files:**
- Create: `src/notifier/jobs.py` (with stubs for the other 2 jobs)
- Create: `tests/unit/test_instant_emit_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_instant_emit_job.py`:

```python
"""Tests for the instant_emit_job."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from src.data.database import (
    BrainCall, EmailLog, PaperTrade, SchedulerJobRun,
)
from src.notifier.jobs import instant_emit_job


def _seed_call(db, call_id, tier=1, conflict="Confirmed", conviction=0.85,
               direction="BUY", ticker="TCS.NS"):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="market", entry_window="now", stop_loss=3700.0,
        target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=tier, tier_conflict=conflict, conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


def test_instant_emit_creates_paper_trade_for_each_new_call(in_memory_db, monkeypatch):
    _seed_call(in_memory_db, "c1", tier=2, conflict="News-only", conviction=0.6)
    _seed_call(in_memory_db, "c2", tier=3, conflict="Conflicted", conviction=0.55)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    # No emails will be sent (none meet the instant criteria)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("should not send")))

    instant_emit_job()

    trades = in_memory_db.query(PaperTrade).all()
    assert len(trades) == 2
    emails = in_memory_db.query(EmailLog).all()
    assert len(emails) == 0


def test_instant_emit_sends_email_for_high_conviction_t1_confirmed(
    in_memory_db, monkeypatch,
):
    _seed_call(in_memory_db, "c-instant", tier=1, conflict="Confirmed",
               conviction=0.85)

    captured = {}

    def fake_send(subject, html, text):
        captured["subject"] = subject
        captured["html"] = html

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake_send)

    instant_emit_job()

    assert "[BRAIN]" in captured.get("subject", "")
    assert "TCS.NS" in captured["subject"]

    emails = in_memory_db.query(EmailLog).all()
    assert len(emails) == 1
    assert emails[0].email_type == "instant_call"
    assert emails[0].related_call_id == "c-instant"
    assert emails[0].status == "sent"


def test_instant_emit_does_not_resend(in_memory_db, monkeypatch):
    """Idempotent — second run on same call sends no new email."""
    _seed_call(in_memory_db, "c-instant", tier=1, conflict="Confirmed",
               conviction=0.85)

    send_count = {"n": 0}

    def fake_send(*a, **k):
        send_count["n"] += 1

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake_send)

    instant_emit_job()
    instant_emit_job()  # second run

    assert send_count["n"] == 1
    emails = in_memory_db.query(EmailLog).all()
    assert len(emails) == 1


def test_instant_emit_skips_call_below_conviction_threshold(
    in_memory_db, monkeypatch,
):
    """tier=1, conflict=Confirmed but conviction < 0.75 → no email, but trade opens."""
    _seed_call(in_memory_db, "c1", tier=1, conflict="Confirmed",
               conviction=0.70)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("should not send")))

    instant_emit_job()

    assert in_memory_db.query(PaperTrade).count() == 1
    assert in_memory_db.query(EmailLog).count() == 0


def test_instant_emit_records_scheduler_run(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)

    instant_emit_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="instant_emit").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert runs[0].finished_at is not None


def test_instant_emit_reverse_call_closes_opposite_open_trade(
    in_memory_db, monkeypatch,
):
    """A REVERSE call should close any open opposite-direction paper_trade."""
    # First: emit a BUY call → opens BUY trade
    _seed_call(in_memory_db, "c-buy", direction="BUY", ticker="TCS.NS")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", lambda *a, **k: None)
    instant_emit_job()
    assert in_memory_db.query(PaperTrade).filter_by(status="open").count() == 1

    # Now: emit a REVERSE call on the same ticker
    _seed_call(in_memory_db, "c-rev", direction="REVERSE", ticker="TCS.NS")
    instant_emit_job()

    # Original BUY trade should be closed
    buy_trade = (in_memory_db.query(PaperTrade)
                  .filter_by(call_id="c-buy").one())
    assert buy_trade.status == "closed_reverse"
    assert buy_trade.exit_reason == "closed_reverse"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_instant_emit_job.py -v
```

Expected: ImportError on `src.notifier.jobs`.

- [ ] **Step 3: Implement jobs.py with instant_emit_job + stubs for other two**

Write `src/notifier/jobs.py`:

```python
"""
The 3 Phase 3 scheduler jobs.

Each opens its own DB session and writes a SchedulerJobRun row. Per-item
failures inside a job are caught and logged so one bad call/trade doesn't
poison the whole run.
"""
import logging
import os
from datetime import date, datetime

from src.data.database import (
    BrainCall, EmailLog, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.notifier.email_sender import send_html_email
from src.notifier.email_templates import (
    render_instant_call_email, render_daily_digest_email,
)
from src.notifier.ledger import PaperTradeLedger
from src.notifier.price_fetcher import get_close_price


logger = logging.getLogger(__name__)


INSTANT_EMAIL_MIN_CONVICTION = float(
    os.getenv("INSTANT_EMAIL_MIN_CONVICTION", "0.75")
)


def _is_instant_criteria(call: BrainCall) -> bool:
    return (call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_EMAIL_MIN_CONVICTION)


def _already_emailed(db, call_id: str) -> bool:
    return db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id=call_id, status="sent",
    ).first() is not None


def instant_emit_job():
    """
    For new BrainCalls without a corresponding PaperTrade:
      1. Fetch current price for the ticker
      2. Open a paper-trade
      3. If the call is REVERSE, close any open opposite-direction trade on the ticker
      4. If the call meets instant criteria, send instant email + log it
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="instant_emit")
    db.add(run); db.commit()

    opened = 0
    emails_sent = 0
    try:
        # Find calls that don't yet have a paper_trade
        new_calls = (db.query(BrainCall)
                       .outerjoin(PaperTrade,
                                  BrainCall.call_id == PaperTrade.call_id)
                       .filter(PaperTrade.trade_id.is_(None))
                       .all())

        ledger = PaperTradeLedger(db)

        for call in new_calls:
            try:
                price = get_close_price(call.ticker)
                if price is None or price <= 0:
                    logger.warning(f"no price for {call.ticker}; skipping")
                    continue

                # If REVERSE, close any open BUY/SELL trade on the same ticker.
                # The brain only emits REVERSE when there's a directional thesis to flip.
                if call.direction == "REVERSE":
                    open_to_reverse = (db.query(PaperTrade)
                        .filter_by(ticker=call.ticker, status="open")
                        .filter(PaperTrade.direction != "REVERSE")
                        .all())
                    for opp in open_to_reverse:
                        ledger.close_for_reverse(opp, current_price=price)

                # Open the new trade (always)
                ledger.open_trade(call, current_price=price)
                opened += 1

                # Instant email if criteria met
                if _is_instant_criteria(call) and not _already_emailed(db, call.call_id):
                    try:
                        subject, html, text = render_instant_call_email(call)
                        send_html_email(subject, html, text)
                        db.add(EmailLog(
                            email_type="instant_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject=subject, related_call_id=call.call_id,
                            status="sent",
                        ))
                        db.commit()
                        emails_sent += 1
                    except Exception as e:
                        logger.exception(f"instant email failed for {call.call_id}")
                        db.add(EmailLog(
                            email_type="instant_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject="(failed)", related_call_id=call.call_id,
                            status="error", error=str(e),
                        ))
                        db.commit()
            except Exception as e:
                logger.exception(f"instant_emit per-call failure {call.call_id}: {e}")

        run.status = "success"
        run.summary = f"{opened} trades opened, {emails_sent} emails sent"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("instant_emit fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def mark_to_market_job():
    """Stub — implemented in Task 9."""
    pass


def daily_digest_job():
    """Stub — implemented in Task 10."""
    pass
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_instant_emit_job.py -v
```

Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/jobs.py tests/unit/test_instant_emit_job.py
git commit -m "feat(notifier): implement instant_emit_job with REVERSE handling and dedup"
```

---

## Task 9: mark_to_market_job

**Files:**
- Modify: `src/notifier/jobs.py` (replace `mark_to_market_job` stub)
- Create: `tests/unit/test_mark_to_market_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mark_to_market_job.py`:

```python
"""Tests for the mark_to_market_job."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
from src.notifier.jobs import mark_to_market_job


def _seed_call_and_trade(db, call_id, ticker="TCS.NS", direction="BUY",
                         entry=100.0, stop=90.0, target=110.0,
                         time_horizon_days=5):
    call = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x", stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
    )
    db.add(call); db.commit()
    trade = PaperTrade(
        trade_id=uuid4().hex, call_id=call_id,
        ticker=ticker, direction=direction, sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=entry, quantity=10000.0/entry,
        stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days,
        expires_at=datetime.utcnow() + timedelta(days=time_horizon_days),
        opened_at=datetime.utcnow(), status="open",
    )
    db.add(trade); db.commit()
    return trade


def test_mtm_closes_position_when_target_hit(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_trade(in_memory_db, "c1", entry=100.0, target=110.0)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 115.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 110.0


def test_mtm_marks_unrealized_when_no_trigger(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_trade(in_memory_db, "c1", entry=100.0,
                                  stop=90.0, target=110.0)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 105.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"
    assert trade.current_price == 105.0
    assert trade.unrealized_pnl_inr > 0


def test_mtm_writes_ledger_xlsx(in_memory_db, monkeypatch, tmp_path):
    _seed_call_and_trade(in_memory_db, "c1")

    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))

    mark_to_market_job()

    assert out.exists()


def test_mtm_skips_position_when_price_unavailable(
    in_memory_db, monkeypatch, tmp_path,
):
    """Delisted/no-data tickers — keep position open, don't crash."""
    trade = _seed_call_and_trade(in_memory_db, "c1")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: None)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"  # not closed


def test_mtm_records_scheduler_run(in_memory_db, monkeypatch, tmp_path):
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="mark_to_market").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mark_to_market_job.py -v
```

Expected: tests fail because `mark_to_market_job` is a stub.

- [ ] **Step 3: Replace mark_to_market_job stub**

In `src/notifier/jobs.py`, add this near the imports:

```python
from src.notifier.ledger_writer import write_ledger_workbook


LEDGER_PATH = os.getenv("LEDGER_PATH", "./ledger.xlsx")
```

Replace the `mark_to_market_job` stub:

```python
def mark_to_market_job():
    """
    For every open paper-trade:
      1. Fetch today's close price for the ticker
      2. Evaluate exit triggers (target / stop / time)
      3. If no trigger, mark unrealized P&L
    Then rewrite the Excel ledger.
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="mark_to_market")
    db.add(run); db.commit()

    closed = 0
    marked = 0
    skipped = 0
    try:
        ledger = PaperTradeLedger(db)
        open_trades = db.query(PaperTrade).filter_by(status="open").all()

        for trade in open_trades:
            try:
                price = get_close_price(trade.ticker)
                if price is None or price <= 0:
                    logger.warning(f"no price for {trade.ticker}; skipping")
                    skipped += 1
                    continue
                triggered = ledger.evaluate_exit(trade, current_price=price)
                if triggered:
                    closed += 1
                else:
                    marked += 1
            except Exception as e:
                logger.exception(f"mtm per-trade failure {trade.trade_id}: {e}")
                skipped += 1

        # Rewrite ledger.xlsx (atomic via temp+rename)
        try:
            write_ledger_workbook(db, LEDGER_PATH)
        except PermissionError:
            logger.warning(f"ledger file locked at {LEDGER_PATH}; skipping write")
        except Exception as e:
            logger.exception(f"ledger write failed: {e}")

        run.status = "success"
        run.summary = f"{closed} closed, {marked} marked, {skipped} skipped"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("mark_to_market fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mark_to_market_job.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/notifier/jobs.py tests/unit/test_mark_to_market_job.py
git commit -m "feat(notifier): implement mark_to_market_job with ledger rewrite"
```

---

## Task 10: daily_digest_job + register all 3 jobs in scheduler

**Files:**
- Modify: `src/notifier/jobs.py` (replace `daily_digest_job` stub)
- Modify: `src/scheduler/scheduler.py` (register the 3 new jobs)
- Create: `tests/unit/test_daily_digest_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_daily_digest_job.py`:

```python
"""Tests for the daily_digest_job."""
from datetime import datetime, timedelta, date
from uuid import uuid4

from src.data.database import (
    BrainCall, EmailLog, PaperTrade, SchedulerJobRun,
)
from src.notifier.jobs import daily_digest_job


def _seed_today_call(db, call_id, ticker="TCS.NS", direction="BUY",
                      tier=1, conflict="Confirmed"):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x", stop_loss=90.0, target_price=110.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=tier, tier_conflict=conflict, conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    db.add(c); db.commit()


def _seed_closed_today(db, ticker="TCS.NS", pnl=200.0):
    t = PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex,
        ticker=ticker, direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=100.0, quantity=100.0,
        stop_loss=90.0, target_price=110.0, time_horizon_days=5,
        expires_at=datetime.utcnow() - timedelta(days=1),
        opened_at=datetime.utcnow() - timedelta(days=2),
        status="closed_target", exit_reason="closed_target",
        closed_at=datetime.utcnow(),
        exit_price=110.0, realized_pnl_inr=pnl, realized_pnl_pct=pnl/10000.0,
    )
    db.add(t); db.commit()


def test_digest_sends_email(in_memory_db, monkeypatch):
    _seed_today_call(in_memory_db, "c1")

    captured = {}
    def fake_send(subject, html, text):
        captured["subject"] = subject
        captured["html"] = html

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake_send)

    daily_digest_job()

    assert "Daily digest" in captured["subject"]
    assert "1 calls" in captured["subject"]
    emails = in_memory_db.query(EmailLog).filter_by(
        email_type="daily_digest").all()
    assert len(emails) == 1
    assert emails[0].digest_date == date.today().isoformat()


def test_digest_dedupes_within_day(in_memory_db, monkeypatch):
    """Run twice on the same day → second run sends no email."""
    _seed_today_call(in_memory_db, "c1")

    sent = {"n": 0}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: sent.update(n=sent["n"] + 1))

    daily_digest_job()
    daily_digest_job()

    assert sent["n"] == 1


def test_digest_includes_today_closes(in_memory_db, monkeypatch):
    _seed_today_call(in_memory_db, "c1")
    _seed_closed_today(in_memory_db, ticker="INFY.NS", pnl=350.0)

    captured = {}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda s, h, t: captured.update(html=h, subject=s))

    daily_digest_job()

    assert "INFY.NS" in captured["html"]
    assert "1 closed" in captured["subject"]


def test_digest_handles_zero_calls_day(in_memory_db, monkeypatch):
    """A truly quiet day still sends a (small) digest."""
    captured = {}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda s, h, t: captured.update(subject=s))

    daily_digest_job()

    assert "0 calls" in captured["subject"]


def test_digest_records_scheduler_run(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: None)

    daily_digest_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="daily_digest").all()
    assert runs[0].status == "success"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_daily_digest_job.py -v
```

Expected: tests fail because `daily_digest_job` is a stub.

- [ ] **Step 3: Replace daily_digest_job stub**

In `src/notifier/jobs.py`, replace the stub:

```python
def _starting_capital_inr() -> float:
    return float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))


def daily_digest_job():
    """
    End-of-day digest:
      1. Aggregate today's BrainCalls + today's closes + today's MTM totals
      2. Render the digest email (HTML + text)
      3. Send + log to email_log (dedup by digest_date)
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="daily_digest")
    db.add(run); db.commit()

    try:
        today = date.today()

        # Dedup: skip if already sent today
        existing = (db.query(EmailLog)
                      .filter_by(email_type="daily_digest",
                                 digest_date=today.isoformat(),
                                 status="sent")
                      .first())
        if existing is not None:
            run.status = "success"
            run.summary = "already sent today; skipped"
            return

        # Today's calls (by timestamp date)
        start_of_day = datetime.combine(today, datetime.min.time())
        end_of_day = datetime.combine(today, datetime.max.time())
        calls_today = (db.query(BrainCall)
                         .filter(BrainCall.timestamp >= start_of_day,
                                 BrainCall.timestamp <= end_of_day)
                         .all())

        # Today's closes
        closed_today = (db.query(PaperTrade)
                          .filter(PaperTrade.closed_at >= start_of_day,
                                  PaperTrade.closed_at <= end_of_day,
                                  PaperTrade.status != "open")
                          .all())

        # Open positions (for portfolio computation)
        open_positions = db.query(PaperTrade).filter_by(status="open").all()

        # Portfolio aggregates
        starting = _starting_capital_inr()
        all_realized = sum(
            (t.realized_pnl_inr or 0)
            for t in db.query(PaperTrade).filter(PaperTrade.status != "open").all()
        )
        unrealized_total = sum((t.unrealized_pnl_inr or 0) for t in open_positions)
        notional_in_open = sum(t.notional_inr for t in open_positions)
        cash = starting + all_realized - notional_in_open
        portfolio_equity = cash + notional_in_open + unrealized_total
        realized_today = sum((t.realized_pnl_inr or 0) for t in closed_today)

        subject, html, text = render_daily_digest_email(
            digest_date=today,
            calls=calls_today,
            closed_trades=closed_today,
            open_positions=open_positions,
            portfolio_equity=portfolio_equity,
            realized_pnl_today=realized_today,
            unrealized_pnl_total=unrealized_total,
        )

        try:
            send_html_email(subject, html, text)
            db.add(EmailLog(
                email_type="daily_digest",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject, digest_date=today.isoformat(),
                status="sent",
            ))
            db.commit()
        except Exception as e:
            logger.exception(f"daily_digest send failed: {e}")
            db.add(EmailLog(
                email_type="daily_digest",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject, digest_date=today.isoformat(),
                status="error", error=str(e),
            ))
            db.commit()
            raise

        run.status = "success"
        run.summary = (f"sent: {len(calls_today)} calls today, "
                       f"{len(closed_today)} closes, P&L {realized_today:+,.0f} ₹")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("daily_digest fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Register the 3 jobs in src/scheduler/scheduler.py**

Open `src/scheduler/scheduler.py`. Find the `start()` function. Inside it, after the existing 4 `sched.add_job(...)` calls (the last one is for `cache_cleanup_job`), and BEFORE the `_seed_active_sectors_if_empty()` call, add these 3 new registrations:

```python
    # Phase 3 jobs
    from src.notifier.jobs import (
        instant_emit_job, mark_to_market_job, daily_digest_job,
    )

    sched.add_job(
        instant_emit_job,
        IntervalTrigger(minutes=5),
        id="instant_emit",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        mark_to_market_job,
        CronTrigger(hour=15, minute=35, timezone=IST),
        id="mark_to_market",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        daily_digest_job,
        CronTrigger(hour=16, minute=30, timezone=IST),
        id="daily_digest",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
```

- [ ] **Step 5: Update the test_scheduler_lifecycle test for 7 jobs**

Open `tests/unit/test_scheduler_lifecycle.py`. Find the `test_start_returns_scheduler_with_4_jobs` test. Update the expected job-id set:

```python
def test_start_returns_scheduler_with_7_jobs(monkeypatch):
    # Patch seed_active_sectors_if_empty to avoid needing the real DB
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    sched = start(embedded_in_api=True)
    assert sched is not None
    job_ids = {j.id for j in sched.get_jobs()}
    assert job_ids == {
        "news_poll", "proactive_scan", "thesis_expiry", "cache_cleanup",
        "instant_emit", "mark_to_market", "daily_digest",
    }
```

(Rename the test function from `..._4_jobs` to `..._7_jobs` for clarity. Other tests in the file don't need changes.)

- [ ] **Step 6: Run, confirm everything passes**

```bash
python -m pytest tests/unit/test_daily_digest_job.py tests/unit/test_scheduler_lifecycle.py -v
```

Expected: 5 + 4 = 9 passed.

```bash
python -m pytest tests/unit/ -q
```

Expected: full unit suite green (~140 tests).

- [ ] **Step 7: Commit**

```bash
git add src/notifier/jobs.py src/scheduler/scheduler.py tests/unit/test_daily_digest_job.py tests/unit/test_scheduler_lifecycle.py
git commit -m "feat(notifier): implement daily_digest_job and register 3 new jobs"
```

---

## Task 11: Integration tests — e2e + dedup

**Files:**
- Create: `tests/integration/test_phase3_e2e.py`
- Create: `tests/integration/test_phase3_dedup_e2e.py`

- [ ] **Step 1: Write end-to-end test**

Write `tests/integration/test_phase3_e2e.py`:

```python
"""End-to-end Phase 3: instant call -> open trade -> price hits target -> close + ledger."""
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, EmailLog, PaperTrade
from src.notifier.jobs import instant_emit_job, mark_to_market_job


@pytest.mark.integration
def test_phase3_e2e_high_conviction_call_to_target_close(
    in_memory_db, monkeypatch, tmp_path,
):
    # Seed a high-conviction Tier-1/Confirmed call
    call = BrainCall(
        call_id="e2e-call", article_id="a1", ticker="TCS.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="strong",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json='["e","T1"]',
        source_news_json='[{"title":"x","url":"u","source":"s"}]',
        per_asset_snapshot_json='{"trend":"Bullish"}',
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    in_memory_db.add(call); in_memory_db.commit()

    captured_email = {}
    def fake_send(subject, html, text):
        captured_email["subject"] = subject

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake_send)
    # Entry at 3800
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3800.0)

    instant_emit_job()

    # Verify: trade opened, instant email sent, email logged
    trade = in_memory_db.query(PaperTrade).filter_by(call_id="e2e-call").one()
    assert trade.entry_price == 3800.0
    assert trade.status == "open"
    assert "[BRAIN]" in captured_email["subject"]

    email = in_memory_db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id="e2e-call").one()
    assert email.status == "sent"

    # Now: simulate price hitting target → run MTM
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3950.0)

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 3900.0
    assert trade.realized_pnl_inr > 0

    # Excel was written
    assert out.exists()
    wb = load_workbook(out)
    closed_sheet = wb["Closed Positions"]
    rows = list(closed_sheet.iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 closed trade
```

- [ ] **Step 2: Write dedup test**

Write `tests/integration/test_phase3_dedup_e2e.py`:

```python
"""Verify Phase 3 dedup across multiple runs."""
from datetime import datetime
from uuid import uuid4

import pytest

from src.data.database import BrainCall, EmailLog, PaperTrade
from src.notifier.jobs import instant_emit_job, daily_digest_job


@pytest.mark.integration
def test_instant_emit_dedupes_paper_trades_and_emails(in_memory_db, monkeypatch):
    """Same call run twice → exactly one trade, one email."""
    call = BrainCall(
        call_id="dedup-call", article_id="a1", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x",
        stop_loss=90.0, target_price=110.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    in_memory_db.add(call); in_memory_db.commit()

    sent = {"n": 0}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: sent.update(n=sent["n"] + 1))

    instant_emit_job()
    instant_emit_job()
    instant_emit_job()

    assert in_memory_db.query(PaperTrade).filter_by(call_id="dedup-call").count() == 1
    assert in_memory_db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id="dedup-call").count() == 1
    assert sent["n"] == 1


@pytest.mark.integration
def test_daily_digest_dedupes_within_day(in_memory_db, monkeypatch):
    sent = {"n": 0}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: sent.update(n=sent["n"] + 1))

    daily_digest_job()
    daily_digest_job()

    assert sent["n"] == 1
```

- [ ] **Step 3: Run all integration tests**

```bash
python -m pytest tests/integration/ -v
```

Expected: 11 passed (9 prior + 2 e2e + 2 dedup, but the 1 dedup test file has 2 tests, so 9+2+2=13 — actually let's just say "all green").

- [ ] **Step 4: Run the full test suite (excluding cost) — final verification**

```bash
python -m pytest tests/ --ignore=tests/cost -q
```

Expected: ~155 passed, 4 skipped (the gated LLM regression).

- [ ] **Step 5: Commit**

```bash
git add tests/integration/test_phase3_e2e.py tests/integration/test_phase3_dedup_e2e.py
git commit -m "test(notifier): add Phase 3 e2e + dedup integration tests"
```

---

## Final verification

```bash
# 1. Full fast suite green
python -m pytest tests/ --ignore=tests/cost -q
# Expect: ~155 passed, 4 skipped (gated llm_regression)

# 2. Boot the API; scheduler starts with 7 jobs
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 7 jobs registered (Phase 2's 4 + Phase 3's 3)

# 3. Manually verify SMTP path is wired (uses real Gmail — counts toward your quota):
#    Wait for the next instant_emit_job cycle (every 5 min) after seeding a Tier-1
#    Confirmed conv>=0.75 brain_call. Watch your praful.kumar1710@gmail.com inbox.

# 4. Mark-to-market manually:
#    Wait for 15:35 IST or trigger the function once via Python REPL:
#      python -c "from src.notifier.jobs import mark_to_market_job; mark_to_market_job()"
#    Then open ./ledger.xlsx — verify all 4 sheets present, populated.

# 5. Daily digest:
#    python -c "from src.notifier.jobs import daily_digest_job; daily_digest_job()"
#    Inbox: digest email arrives.

# 6. Inspect data
sqlite3 test.db "SELECT trade_id, ticker, direction, status, realized_pnl_inr FROM paper_trades ORDER BY opened_at DESC LIMIT 20;"
sqlite3 test.db "SELECT id, email_type, status, sent_at FROM email_log ORDER BY sent_at DESC LIMIT 20;"
```

### Definition of done for Phase 3

- [ ] All 11 tasks committed.
- [ ] `python -m pytest tests/ --ignore=tests/cost` passes.
- [ ] `uvicorn src.main:app` boots; `/scheduler/status` shows **7 jobs** with IST `next_run` timestamps.
- [ ] An emitted Tier-1 / Confirmed / conv≥0.75 brain_call produces an instant email within 5 min.
- [ ] Mark-to-market job updates `ledger.xlsx` daily; 4 sheets present.
- [ ] Daily digest email arrives at 16:30 IST with per-cell stats.
- [ ] Re-running `instant_emit_job` on the same call emits **0 duplicate emails** and creates **0 duplicate trades**.
- [ ] A REVERSE call from the brain auto-closes the matching opposite-direction open trade with `exit_reason='closed_reverse'`.

---

## Out of scope (per spec)

- **Derivatives + mutual fund data** (Phase 4)
- **Frontend React UI** (after backend complete)
- **Real-money execution** (forever)
- **Multi-recipient distribution lists**
- **Email snooze / muting / preferences UI**
- **Backtesting harness on historical data**
- **P&L charting in email body** (text only for v1)
- **Slippage / commissions / taxes**
- **Multi-currency**
- **Pessimistic execution** (gap-through-stops; v2 graduation)
