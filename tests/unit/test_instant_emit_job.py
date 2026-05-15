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
        call_id=call_id, article_id=call_id, ticker=ticker, direction=direction,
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


def test_instant_emit_skips_when_equity_cap_exceeded(in_memory_db, monkeypatch):
    """When equity exposure is at cap, new equity calls are skipped, not opened."""
    from src.notifier import jobs
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade
    from datetime import datetime
    from uuid import uuid4
    import time

    # Pre-fill equity exposure to exact cap (₹6L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE.NS",
        direction="BUY", notional_inr=CAPS["equity"], entry_price=100.0,
        quantity=CAPS["equity"] / 100.0, status="open", asset_class="equity",
    ))
    in_memory_db.commit()

    # Seed a high-conviction equity BrainCall that would normally open
    seed = BrainCall(
        call_id=uuid4().hex,
        article_id=f"seed-{uuid4().hex}",
        ticker="INFY.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5, reasoning="cap-exceed test",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed); in_memory_db.commit()

    monkeypatch.setattr(jobs, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(jobs, "get_close_price", lambda t: 1500.0)

    jobs.instant_emit_job()

    # No new trade for the seeded call (only the pre-fill remains)
    new_trades = in_memory_db.query(PaperTrade).filter_by(
        ticker="INFY.NS", status="open").all()
    assert len(new_trades) == 0

    # Run summary records cap_exceeded
    from src.data.database import SchedulerJobRun
    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
    assert "1 cap_exceeded" in (last_run.summary or "")


def test_instant_emit_records_no_price_in_summary(in_memory_db, monkeypatch):
    """MCX/commodity/unknown tickers (yfinance returns None) must surface as
    `no_price` count in the run summary — they were silently dropping signals."""
    _seed_call(in_memory_db, "c-mcx", tier=1, conflict="Confirmed",
               conviction=0.85, ticker="MCX_CRUDE")
    _seed_call(in_memory_db, "c-good", tier=2, conflict="News-only",
               conviction=0.6, ticker="TCS.NS")

    def fake_price(ticker):
        return None if ticker == "MCX_CRUDE" else 100.0

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", fake_price)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", lambda *a, **k: None)

    instant_emit_job()

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "1 no_price" in (last_run.summary or "")
    # Good ticker still got opened
    assert in_memory_db.query(PaperTrade).filter_by(ticker="TCS.NS").count() == 1
    assert in_memory_db.query(PaperTrade).filter_by(ticker="MCX_CRUDE").count() == 0


# ===== Soft-notify path =====

def _capture_emails(monkeypatch):
    """Re-patch send_html_email (autouse no-op) with a capture function."""
    captured: list[dict] = []

    def fake(subject, html, text):
        captured.append({"subject": subject, "html": html, "text": text})

    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake)
    return captured


def test_soft_notify_fires_for_t1_news_only_high_conviction(
    in_memory_db, monkeypatch,
):
    """T1 News-only conv >= 0.80 → [BRAIN-soft] email + soft_call EmailLog."""
    _seed_call(in_memory_db, "c-soft", tier=1, conflict="News-only",
               conviction=0.85, ticker="RELIANCE.NS")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()

    assert len(captured) == 1
    assert captured[0]["subject"].startswith("[BRAIN-soft]")
    assert "RELIANCE.NS" in captured[0]["subject"]

    log = in_memory_db.query(EmailLog).filter_by(
        related_call_id="c-soft").one()
    assert log.email_type == "soft_call"
    assert log.status == "sent"


def test_soft_notify_fires_for_mcx_even_when_no_price(
    in_memory_db, monkeypatch,
):
    """MCX_CRUDE has no yfinance price → no trade opens, but the soft email
    must still go out so the user sees the brain's high-conviction view.
    This was the user's exact 2026-04-29 pain point."""
    _seed_call(in_memory_db, "c-mcx", tier=1, conflict="News-only",
               conviction=0.80, ticker="MCX_CRUDE")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: None)

    instant_emit_job()

    # Email went out
    assert len(captured) == 1
    assert "[BRAIN-soft]" in captured[0]["subject"]
    assert "MCX_CRUDE" in captured[0]["subject"]
    # No paper trade opened (no price)
    assert in_memory_db.query(PaperTrade).filter_by(ticker="MCX_CRUDE").count() == 0


def test_soft_notify_does_not_fire_for_low_conviction(in_memory_db, monkeypatch):
    """T1 News-only conv 0.79 is below the 0.80 soft threshold → no email."""
    _seed_call(in_memory_db, "c-low", tier=1, conflict="News-only",
               conviction=0.79, ticker="RELIANCE.NS")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()

    assert captured == []
    assert in_memory_db.query(EmailLog).filter_by(
        related_call_id="c-low").count() == 0


def test_soft_notify_does_not_fire_for_tier_2(in_memory_db, monkeypatch):
    """Soft requires tier 1; tier 2 stays silent regardless of conviction."""
    _seed_call(in_memory_db, "c-t2", tier=2, conflict="News-only",
               conviction=0.95, ticker="RELIANCE.NS")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()

    assert captured == []


def test_soft_notify_does_not_fire_for_confirmed(in_memory_db, monkeypatch):
    """Confirmed calls go through the strict [BRAIN] path, not soft."""
    _seed_call(in_memory_db, "c-confirmed", tier=1, conflict="Confirmed",
               conviction=0.85, ticker="RELIANCE.NS")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()

    # Strict path fired (one email, [BRAIN] prefix), soft did not
    assert len(captured) == 1
    assert captured[0]["subject"].startswith("[BRAIN] ")  # not [BRAIN-soft]
    log = in_memory_db.query(EmailLog).filter_by(
        related_call_id="c-confirmed").one()
    assert log.email_type == "instant_call"


def test_soft_notify_idempotent_across_runs(in_memory_db, monkeypatch):
    """Second run on the same call sends no second soft email."""
    _seed_call(in_memory_db, "c-soft", tier=1, conflict="News-only",
               conviction=0.85, ticker="RELIANCE.NS")

    captured = _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()
    instant_emit_job()  # second run

    assert len(captured) == 1
    assert in_memory_db.query(EmailLog).filter_by(
        related_call_id="c-soft", email_type="soft_call").count() == 1


def test_soft_notify_run_summary_records_count(in_memory_db, monkeypatch):
    _seed_call(in_memory_db, "c-soft1", tier=1, conflict="News-only",
               conviction=0.85, ticker="RELIANCE.NS")
    _seed_call(in_memory_db, "c-soft2", tier=1, conflict="News-only",
               conviction=0.81, ticker="HDFCBANK.NS")

    _capture_emails(monkeypatch)
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 1500.0)

    instant_emit_job()

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "2 soft emails sent" in (last_run.summary or "")


def test_instant_emit_mcx_only_skips_non_mcx_tickers(in_memory_db, monkeypatch):
    """mcx_only=True must restrict processing to MCX_* tickers so the evening
    cron (16-23 IST, after NSE close) doesn't open equity trades at stale
    close-of-day prices."""
    _seed_call(in_memory_db, "c-equity", tier=2, conflict="News-only",
               conviction=0.6, ticker="TCS.NS")
    _seed_call(in_memory_db, "c-mcx", tier=2, conflict="News-only",
               conviction=0.6, ticker="MCX_SILVER")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)

    instant_emit_job(mcx_only=True)

    trades = in_memory_db.query(PaperTrade).all()
    assert len(trades) == 1
    assert trades[0].ticker == "MCX_SILVER"
    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit_mcx")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert last_run is not None
    assert "1 trades opened" in (last_run.summary or "")


def test_instant_emit_mcx_only_does_not_match_mcx_dot_ns_equity(
    in_memory_db, monkeypatch,
):
    """SQL LIKE treats `_` as a single-char wildcard, so 'MCX_%' naively also
    matches MCX.NS (Multi Commodity Exchange of India Ltd — an equity that
    must stay on the 9-15 IST gate). The filter must escape the underscore."""
    _seed_call(in_memory_db, "c-mcx-ns", tier=2, conflict="News-only",
               conviction=0.6, ticker="MCX.NS")
    _seed_call(in_memory_db, "c-mcx-gold", tier=2, conflict="News-only",
               conviction=0.6, ticker="MCX_GOLD")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)

    instant_emit_job(mcx_only=True)

    trades = in_memory_db.query(PaperTrade).all()
    assert len(trades) == 1
    assert trades[0].ticker == "MCX_GOLD"
