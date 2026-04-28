"""End-to-end portfolio cap behavior: 60 equity calls fit at cap, 61st bounces."""
import time
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, EmailLog,
)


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
def test_60_equity_calls_fit_61st_bounces_then_resumes_after_close(in_memory_db):
    """
    Equity cap is 60% of ₹10L = ₹6L. TRADE_SIZE_INR is ₹10K. Math: 60 trades exactly.

    Scenario:
      1. Seed 60 high-conviction equity calls → fire instant_emit → 60 trades open
      2. Seed 1 more (61st) → fire again → 0 new trades, summary shows 1 cap_exceeded
      3. Manually close 1 of the 60 open trades → fire again → 1 new trade opens
    """
    from src.notifier import jobs

    # 1. Seed 60 calls and fire
    for i in range(60):
        _seed_equity_call(in_memory_db, ticker=f"STK{i:02d}.NS")

    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_1 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_1 == 60, f"expected 60 trades, got {open_count_1}"

    # 2. Seed 61st call, fire again, expect cap_exceeded
    seed_61 = _seed_equity_call(in_memory_db, ticker="STK60.NS")
    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_2 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_2 == 60, f"61st should not have opened; got {open_count_2}"

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "1 cap_exceeded" in last_run.summary

    # 3. Manually close one of the open trades
    one_to_close = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").first()
    one_to_close.status = "closed_target"
    one_to_close.realized_pnl_inr = 1000.0
    in_memory_db.commit()

    # Fire again — the 61st call should now succeed
    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_3 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_3 == 60, f"after close+open, should still be 60; got {open_count_3}"

    # The 61st call should now have a paper trade
    new_trade = in_memory_db.query(PaperTrade).filter_by(
        call_id=seed_61.call_id).first()
    assert new_trade is not None
    assert new_trade.ticker == "STK60.NS"
    assert new_trade.status == "open"
