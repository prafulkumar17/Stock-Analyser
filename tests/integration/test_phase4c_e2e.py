"""End-to-end portfolio cap behavior: 60 equity proposals approve, the 61st
bounces at the approval-time cap, then succeeds once a slot frees up.

Cap enforcement moved from instant_emit_job (old: allocation_guard's 60%-of-
capital equity cap) to approval-time (new: the flat global MAX_OPEN_TRADES
count cap in src/options/approval.py — Task C4). instant_emit_job itself no
longer gates on any cap; it proposes unconditionally and lets approval decide.
MAX_OPEN_TRADES is monkeypatched to 60 here so the scenario's scale/intent
("60 fit, 61st bounces, then resumes after a close") is preserved exactly —
only the *mechanism* enforcing it changed.
"""
import time
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.options import approval


def _seed_equity_call(db, ticker: str) -> BrainCall:
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"e2e-{uuid4().hex}",
        ticker=ticker,
        direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5,
        reasoning="phase4c e2e seed",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


@pytest.mark.integration
def test_60_equity_calls_fit_61st_bounces_then_resumes_after_close(
    in_memory_db, monkeypatch,
):
    """
    Scenario:
      1. Seed 60 high-conviction equity calls → fire instant_emit → 60
         proposals created → approve all 60 → 60 trades open
      2. Seed 1 more (61st) → fire again → proposal created (unconditional;
         emit no longer gates) but its approval is BLOCKED by the cap → 0
         new trades
      3. Manually close 1 of the 60 open trades → re-approve the 61st → it
         now succeeds
    """
    from src.notifier import jobs

    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 60)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 1500.0)

    # 1. Seed 60 calls, fire emit, approve every resulting proposal
    for i in range(60):
        _seed_equity_call(in_memory_db, ticker=f"STK{i:02d}.NS")

    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    pending = in_memory_db.query(TradeProposal).filter_by(status="pending").all()
    assert len(pending) == 60
    for p in pending:
        res = approval.approve_proposal(in_memory_db, p.proposal_id)
        assert res.ok, res.reason

    open_count_1 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_1 == 60, f"expected 60 trades, got {open_count_1}"

    # 2. Seed 61st call, fire emit again — a proposal is created
    # unconditionally (emit no longer caps), but approval hits the cap.
    seed_61 = _seed_equity_call(in_memory_db, ticker="STK60.NS")
    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    prop_61 = in_memory_db.query(TradeProposal).filter_by(
        call_id=seed_61.call_id).one()
    assert prop_61.status == "pending"

    res_blocked = approval.approve_proposal(in_memory_db, prop_61.proposal_id)
    assert res_blocked.ok is False, "61st should have bounced at the cap"
    assert "cap" in res_blocked.reason.lower()

    open_count_2 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_2 == 60, f"61st should not have opened; got {open_count_2}"
    assert prop_61.status == "pending"  # blocked approval doesn't consume it

    # 3. Manually close one of the open trades
    one_to_close = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").first()
    one_to_close.status = "closed_target"
    one_to_close.realized_pnl_inr = 1000.0
    in_memory_db.commit()

    # Re-approve the 61st — a slot is now free, it should succeed
    res_ok = approval.approve_proposal(in_memory_db, prop_61.proposal_id)
    assert res_ok.ok is True, res_ok.reason

    open_count_3 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_3 == 60, f"after close+open, should still be 60; got {open_count_3}"

    # The 61st call should now have an open paper trade
    new_trade = in_memory_db.query(PaperTrade).filter_by(
        call_id=seed_61.call_id).first()
    assert new_trade is not None
    assert new_trade.ticker == "STK60.NS"
    assert new_trade.status == "open"
