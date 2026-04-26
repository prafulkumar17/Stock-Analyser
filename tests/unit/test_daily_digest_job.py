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
        call_id=call_id, article_id=call_id, ticker=ticker, direction=direction,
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
