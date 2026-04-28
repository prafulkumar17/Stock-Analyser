"""End-to-end: high-conviction commodity BrainCall → option emit + paper trade."""
import time
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun,
)


@pytest.mark.integration
def test_full_pipeline_commodity_call_to_open_paper_trade(in_memory_db):
    """Seed an MCX_GOLD high-conviction call → fire emit → verify PaperTrade lands."""
    from src.options import commodity_job

    # 1. Seed an MCX_GOLD call in the DB
    seed = BrainCall(
        call_id=uuid4().hex,
        article_id=f"e2e-seed-{uuid4().hex}",
        ticker="MCX_GOLD",
        direction="BUY",
        entry_price="market",
        entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5,
        reasoning="e2e seed: gold rallies on Fed dovish pivot",
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed)
    in_memory_db.commit()

    # 2. Mock the broker layer (not the commodity_job itself)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0):
        commodity_job.commodity_option_emit_job()

    # 3. Verify a BrainCall row was created with option metadata
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "MCX_GOLDM"
    assert oc.option_strike == 65000.0     # banker's round of 65043 at ₹100
    assert oc.option_type == "CE"          # BUY → CE
    assert oc.option_lot_size == 100
    assert oc.article_id == f"option-commodity-{seed.call_id}"
    assert oc.generated_by == "commodity_emit"

    # 4. Verify a PaperTrade row was created
    trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option", status="open").all()
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_price == 120.0
    assert t.quantity == 100               # lot_size 100 × 1 lot
    assert t.notional_inr == 12000.0       # 120 × 100
    # Options use ratio-based exits (OPTION_STOP_RATIO=0.5, OPTION_TARGET_RATIO=2.0)
    # applied at evaluate_exit_option() time — stop_loss/target_price are NOT stored
    # on the trade row. ledger_helpers.open_option_trade explicitly sets them to None.
    assert t.stop_loss is None
    assert t.target_price is None

    # 5. Re-fire — already-emitted dedup means 0 new
    sjr = in_memory_db.query(SchedulerJobRun).first()
    sjr.finished_at = datetime.utcnow() - timedelta(hours=24)
    in_memory_db.commit()
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65100.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_premium", return_value=130.0):
        commodity_job.commodity_option_emit_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1   # still just the one
    assert in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").count() == 1
