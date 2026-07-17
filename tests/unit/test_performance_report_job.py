"""Test the weekly performance_report_job wiring."""
from datetime import datetime

import src.notifier.jobs as jobs
from src.data.database import BrainCall, EmailLog, PaperTrade, SchedulerJobRun


def _patch_session_local(monkeypatch, db):
    monkeypatch.setattr(jobs, "SessionLocal", lambda: db)


def test_performance_report_job_sends_email_and_records_run(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)

    sent = {}
    monkeypatch.setattr(jobs, "send_html_email",
                        lambda subject, html, text: sent.update(subject=subject, html=html))
    # skip the network NIFTY fetches (benchmark + per-trade history)
    monkeypatch.setattr("src.analysis.performance_report._nifty_buyhold_return_pct",
                        lambda s, e: None)
    monkeypatch.setattr("src.analysis.performance_report._nifty_closes_by_date",
                        lambda s, e: {})

    db.add(BrainCall(call_id="c1", article_id="a1", ticker="RELIANCE.NS",
                     direction="BUY", tier_depth=1, tier_conflict="Confirmed",
                     conviction=0.9, hour_bucket=9))
    db.add(PaperTrade(trade_id="t1", call_id="c1", ticker="RELIANCE.NS",
                      direction="BUY", status="closed_target", generated_by="news_event",
                      asset_class="equity", notional_inr=1000, realized_pnl_inr=120,
                      opened_at=datetime(2026, 5, 1), closed_at=datetime(2026, 5, 3)))
    db.commit()

    jobs.performance_report_job()

    assert "PERF" in sent.get("subject", "")
    run = db.query(SchedulerJobRun).filter_by(job_name="performance_report").one()
    assert run.status == "success"
    assert db.query(EmailLog).filter_by(email_type="performance_report").count() == 1


def test_performance_report_job_handles_empty_ledger(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr(jobs, "send_html_email", lambda *a, **k: None)
    monkeypatch.setattr("src.analysis.performance_report._nifty_buyhold_return_pct",
                        lambda s, e: None)

    jobs.performance_report_job()  # no trades — must not crash

    run = db.query(SchedulerJobRun).filter_by(job_name="performance_report").one()
    assert run.status == "success"
