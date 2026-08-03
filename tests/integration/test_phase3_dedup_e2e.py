"""Verify Phase 3 dedup across multiple runs."""
from datetime import datetime
from uuid import uuid4

import pytest

from src.data.database import BrainCall, EmailLog, PaperTrade, TradeProposal
from src.notifier.jobs import instant_emit_job, daily_digest_job
from src.options.approval import approve_proposal


@pytest.fixture(autouse=True)
def _enable_instant_call_emails(monkeypatch):
    """Per-signal call emails ship disabled (INSTANT_CALL_EMAILS_ENABLED, off
    since 2026-08-03). These tests cover that path, so switch it on for them —
    the code must keep working if it is ever re-enabled."""
    import src.notifier.jobs as _jobs
    monkeypatch.setattr(_jobs, "INSTANT_CALL_EMAILS_ENABLED", True)



@pytest.mark.integration
def test_instant_emit_dedupes_paper_trades_and_emails(in_memory_db, monkeypatch):
    """Same call run 3x → exactly one proposal, one email; approving that one
    proposal opens exactly one trade."""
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

    # Emit-stage dedup: exactly one proposal despite 3 runs (create_proposal is
    # idempotent on call_id).
    proposals = in_memory_db.query(TradeProposal).filter_by(call_id="dedup-call").all()
    assert len(proposals) == 1
    assert in_memory_db.query(PaperTrade).filter_by(call_id="dedup-call").count() == 0

    assert in_memory_db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id="dedup-call").count() == 1
    assert sent["n"] == 1

    # Approving the single proposal opens exactly one trade — proves the
    # emit-side dedup carries all the way through to the open-trade end state.
    monkeypatch.setattr("src.options.approval.get_close_price", lambda t: 100.0)
    result = approve_proposal(in_memory_db, proposals[0].proposal_id)
    assert result.ok is True
    assert in_memory_db.query(PaperTrade).filter_by(call_id="dedup-call").count() == 1


@pytest.mark.integration
def test_daily_digest_dedupes_within_day(in_memory_db, monkeypatch):
    sent = {"n": 0}
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: sent.update(n=sent["n"] + 1))

    daily_digest_job()
    daily_digest_job()

    assert sent["n"] == 1
