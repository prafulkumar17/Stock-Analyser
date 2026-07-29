"""End-to-end: high-conviction commodity BrainCall → option proposal → approve
→ paper trade."""
import time
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, TradeProposal,
)
from src.options import approval
from src.options.chain_fetcher import OptionSnapshot
from src.options.ledger_helpers import OPTION_LOTS_PER_TRADE
from src.options.levels import (
    compute_option_levels, default_atr_pct_for_underlying,
)

# lot_size 100 (Goldm) × OPTION_LOTS_PER_TRADE. The latter defaults to 1 but
# is overridden to 2 in this repo's .env (aggressive sizing) — compute from
# the real runtime constant instead of hardcoding a stale literal.
_QTY = 100 * OPTION_LOTS_PER_TRADE


def _snap(premium: float) -> OptionSnapshot:
    # delta=None so compute_option_levels falls back to the flat 0.5/2.0
    # premium-ratio band — this test only cares about proposal→trade wiring,
    # not Greek-aware level math.
    return OptionSnapshot(
        premium=premium, underlying_spot=65043.0, iv=14.0, delta=0.5,
        gamma=None, theta=None, vega=None, oi=None, volume=None,
        bid=None, ask=None,
    )


@pytest.mark.integration
def test_full_pipeline_commodity_call_to_open_paper_trade(in_memory_db):
    """Seed an MCX_GOLD high-conviction call → fire emit → verify a pending
    proposal lands → approve it → verify the PaperTrade lands."""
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

    # 2. Mock the broker layer (not the commodity_job itself).
    # commodity_option_emit_job prices via get_option_snapshot (not the thin
    # get_option_premium wrapper) — mock the function actually called.
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_snapshot",
               side_effect=lambda u, s, e, t: _snap(120.0)):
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

    # 3b. Verify a pending TradeProposal was created — commodity_emit no
    # longer opens a trade directly; approval does, at a fresh premium.
    proposal = in_memory_db.query(TradeProposal).filter_by(call_id=oc.call_id).one()
    assert proposal.status == "pending"
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0

    # 4. Approve at the same fresh premium (approval re-fetches its own
    # snapshot via src.options.approval.get_option_snapshot).
    with patch.object(approval, "get_option_snapshot",
                       side_effect=lambda u, s, e, t: _snap(120.0)):
        result = approval.approve_proposal(in_memory_db, proposal.proposal_id)
    assert result.ok is True

    trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option", status="open").all()
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_price == 120.0
    assert t.quantity == _QTY               # lot_size 100 × lots-per-trade
    assert t.notional_inr == 120.0 * _QTY

    # Delta-leverage level computation (src/options/levels.py) recomputes
    # stop/target off the FRESH approval-time premium and the leg's own
    # delta / spot.
    expected_stop, expected_target = compute_option_levels(
        entry=120.0, delta=0.5,
        underlying_atr_pct=default_atr_pct_for_underlying("MCX_GOLDM"),
        underlying_spot=65043.0,
    )
    assert t.stop_loss == expected_stop
    assert t.target_price == expected_target

    # 5. Re-fire — already-emitted dedup means 0 new (still gated on the
    # source equity call's article_id, unaffected by propose/approve).
    sjr = in_memory_db.query(SchedulerJobRun).first()
    sjr.finished_at = datetime.utcnow() - timedelta(hours=24)
    in_memory_db.commit()
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65100.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_snapshot",
               side_effect=lambda u, s, e, t: _snap(130.0)):
        commodity_job.commodity_option_emit_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1   # still just the one
    assert in_memory_db.query(TradeProposal).filter_by(
        asset_class="option").count() == 1   # still just the one
    assert in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").count() == 1
