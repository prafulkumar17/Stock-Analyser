"""Verify Phase 4b-i schema: 7 new option columns on BrainCall + PaperTrade."""
from datetime import datetime, date
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade


def test_brain_call_has_option_columns(in_memory_db):
    c = BrainCall(
        call_id="call-opt-1", article_id="opt-art", ticker="NIFTY-23000-CE-2026-05-08",
        direction="BUY",
        entry_price="145.30", entry_window="now", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        # New Phase 4b-i fields:
        option_underlying="NIFTY",
        option_type="CE",
        option_strike=23000.0,
        option_expiry=date(2026, 5, 8),
        option_lot_size=50,
        option_lots=1,
        straddle_id=None,
    )
    in_memory_db.add(c); in_memory_db.commit()

    fetched = in_memory_db.query(BrainCall).filter_by(call_id="call-opt-1").one()
    assert fetched.option_underlying == "NIFTY"
    assert fetched.option_type == "CE"
    assert fetched.option_strike == 23000.0
    assert fetched.option_expiry == date(2026, 5, 8)
    assert fetched.option_lot_size == 50
    assert fetched.option_lots == 1
    assert fetched.straddle_id is None


def test_brain_call_default_asset_class_unchanged(in_memory_db):
    """Existing equity calls (without option_* set) still default to asset_class='equity'."""
    c = BrainCall(
        call_id="call-eq", article_id="art-eq", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    in_memory_db.add(c); in_memory_db.commit()
    refetched = in_memory_db.query(BrainCall).filter_by(call_id="call-eq").one()
    assert refetched.asset_class == "equity"
    assert refetched.option_underlying is None
    assert refetched.option_strike is None


def test_paper_trade_has_option_columns(in_memory_db):
    bc = BrainCall(
        call_id="c-opt", article_id="a-opt",
        ticker="BANKNIFTY-49500-PE-2026-05-29", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=20, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="Banking", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
    )
    in_memory_db.add(bc); in_memory_db.commit()

    sid = uuid4().hex
    t = PaperTrade(
        trade_id="tid-opt", call_id="c-opt",
        ticker="BANKNIFTY-49500-PE-2026-05-29", direction="BUY",
        sector="Banking", tier=1, conflict_bucket="Confirmed",
        generated_by="option_translation",
        notional_inr=7275.0,  # 485 * 15 lots
        entry_price=485.0, quantity=15.0,
        time_horizon_days=20, expires_at=datetime.utcnow(),
        # New Phase 4b-i fields:
        asset_class="option",
        option_underlying="BANKNIFTY",
        option_type="PE",
        option_strike=49500.0,
        option_expiry=date(2026, 5, 29),
        option_lot_size=15,
        option_lots=1,
        straddle_id=sid,
    )
    in_memory_db.add(t); in_memory_db.commit()
    refetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-opt").one()
    assert refetched.option_underlying == "BANKNIFTY"
    assert refetched.option_strike == 49500.0
    assert refetched.option_lot_size == 15
    assert refetched.straddle_id == sid
