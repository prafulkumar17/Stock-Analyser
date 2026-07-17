"""Tests for proposal_expiry_job — session-close expiry of stale TradeProposals (Task C6)."""
from datetime import datetime, timedelta
from uuid import uuid4

from src.data.database import BrainCall, SchedulerJobRun, TradeProposal


def _patch_session_local(monkeypatch, db):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: db)


def _seed_call(db, call_id, ticker="TCS.NS", direction="BUY"):
    c = BrainCall(
        call_id=call_id, article_id=call_id, ticker=ticker, direction=direction,
        entry_price="market", entry_window="now",
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class="equity",
    )
    db.add(c); db.commit()
    return c


def _seed_pending_proposal(db, call, proposal_id, entry=100.0):
    p = TradeProposal(
        proposal_id=proposal_id, call_id=call.call_id, asset_class=call.asset_class,
        ticker=call.ticker, direction=call.direction,
        proposed_entry_price=entry, proposed_stop=entry * 0.9, proposed_target=entry * 1.1,
        status="pending", created_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(hours=1),
    )
    db.add(p); db.commit()
    return p


def test_expiry_job_marks_stale(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    call = _seed_call(db, "c1")
    p = _seed_pending_proposal(db, call, "p1", entry=100.0)
    p.expires_at = datetime.utcnow() - timedelta(minutes=1); db.commit()
    from src.scheduler.jobs import proposal_expiry_job
    proposal_expiry_job()
    assert db.query(TradeProposal).filter_by(proposal_id="p1").one().status == "expired"


def test_expiry_job_records_scheduler_run(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    call = _seed_call(db, "c2")
    p = _seed_pending_proposal(db, call, "p2", entry=100.0)
    p.expires_at = datetime.utcnow() - timedelta(minutes=1); db.commit()

    from src.scheduler.jobs import proposal_expiry_job
    proposal_expiry_job()

    runs = db.query(SchedulerJobRun).filter_by(job_name="proposal_expiry").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert runs[0].finished_at is not None
    assert "1" in runs[0].summary


def test_expiry_job_leaves_unexpired_proposals_pending(in_memory_db, monkeypatch):
    """A proposal whose expires_at is still in the future must stay pending."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    call = _seed_call(db, "c3")
    _seed_pending_proposal(db, call, "p3", entry=100.0)

    from src.scheduler.jobs import proposal_expiry_job
    proposal_expiry_job()

    assert db.query(TradeProposal).filter_by(proposal_id="p3").one().status == "pending"
