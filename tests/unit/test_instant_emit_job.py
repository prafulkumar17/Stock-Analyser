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
