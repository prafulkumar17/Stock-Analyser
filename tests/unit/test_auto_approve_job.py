"""Tests for auto_approve_job (hands-off paper validation)."""
from datetime import datetime, timedelta

import src.notifier.jobs as jobs
import src.options.approval as approval
from src.data.database import BrainCall, PaperTrade, SchedulerJobRun, TradeProposal


def _patch(monkeypatch, db, *, enabled=True, price=250.0):
    monkeypatch.setattr(jobs, "SessionLocal", lambda: db)
    monkeypatch.setattr(jobs, "AUTO_APPROVE_PROPOSALS", enabled)
    monkeypatch.setattr(approval, "get_close_price", lambda t: price)


def _seed_pending(db, n, *, stop=240.0, target=270.0):
    for i in range(n):
        cid = f"c{i}"
        db.add(BrainCall(
            call_id=cid, article_id=f"a{i}", ticker=f"T{i}.NS", direction="BUY",
            tier_depth=1, tier_conflict="Confirmed", conviction=0.9, hour_bucket=9,
            stop_loss=stop, target_price=target, asset_class="equity",
        ))
        db.add(TradeProposal(
            proposal_id=f"p{i}", call_id=cid, asset_class="equity",
            ticker=f"T{i}.NS", direction="BUY", proposed_entry_price=250.0,
            proposed_stop=stop, proposed_target=target, status="pending",
            created_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(hours=2),
        ))
    db.commit()


def test_auto_approve_disabled_is_noop(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch(monkeypatch, db, enabled=False)
    _seed_pending(db, 2)

    jobs.auto_approve_job()

    assert db.query(PaperTrade).count() == 0
    run = db.query(SchedulerJobRun).filter_by(job_name="auto_approve").one()
    assert run.status == "success"
    assert "disabled" in (run.summary or "")


def test_auto_approve_opens_paper_trades_for_pending(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch(monkeypatch, db, enabled=True)
    _seed_pending(db, 3)

    jobs.auto_approve_job()

    assert db.query(PaperTrade).filter_by(status="open").count() == 3
    assert db.query(TradeProposal).filter_by(status="approved").count() == 3
    run = db.query(SchedulerJobRun).filter_by(job_name="auto_approve").one()
    assert "3 auto-approved" in (run.summary or "")


def test_auto_approve_respects_open_trade_cap(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch(monkeypatch, db, enabled=True)
    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 2)  # only 2 slots
    _seed_pending(db, 5)

    jobs.auto_approve_job()

    # cap stops it at 2 open; the rest stay pending
    assert db.query(PaperTrade).filter_by(status="open").count() == 2
    assert db.query(TradeProposal).filter_by(status="pending").count() == 3
