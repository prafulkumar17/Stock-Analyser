"""Verify Phase 4a schema: 6 new columns on BrainCall + PaperTrade."""
from datetime import datetime
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade


def test_brain_call_has_mf_columns(in_memory_db):
    c = BrainCall(
        call_id="call-1", article_id="a1", ticker="120323", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345,
        # New Phase 4a fields
        asset_class="mf",
        mf_scheme_code="120323",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        mf_category="sector_it",
        sharpe_at_pick=1.85,
        nav_history_window_days=365,
    )
    in_memory_db.add(c); in_memory_db.commit()

    fetched = in_memory_db.query(BrainCall).filter_by(call_id="call-1").one()
    assert fetched.asset_class == "mf"
    assert fetched.mf_scheme_code == "120323"
    assert fetched.mf_scheme_name == "Tata Digital India Fund - Direct Growth"
    assert fetched.mf_category == "sector_it"
    assert fetched.sharpe_at_pick == 1.85
    assert fetched.nav_history_window_days == 365


def test_brain_call_default_asset_class_is_equity(in_memory_db):
    """Existing equity calls (without asset_class set) should default to 'equity'."""
    c = BrainCall(
        call_id="call-eq", article_id="a-eq", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    in_memory_db.add(c); in_memory_db.commit()
    refetched = in_memory_db.query(BrainCall).filter_by(call_id="call-eq").one()
    assert refetched.asset_class == "equity"
    assert refetched.mf_scheme_code is None


def test_paper_trade_has_mf_columns(in_memory_db):
    # First seed a brain_call (FK target)
    bc = BrainCall(
        call_id="c-mf", article_id="a-mf", ticker="120323", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        hour_bucket=12345, asset_class="mf",
    )
    in_memory_db.add(bc); in_memory_db.commit()

    t = PaperTrade(
        trade_id="tid-mf", call_id="c-mf",
        ticker="120323", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        time_horizon_days=90, expires_at=datetime.utcnow(),
        # New Phase 4a fields
        asset_class="mf",
        mf_scheme_code="120323",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        mf_category="sector_it",
        sharpe_at_pick=1.85,
        nav_history_window_days=365,
    )
    in_memory_db.add(t); in_memory_db.commit()
    refetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-mf").one()
    assert refetched.asset_class == "mf"
    assert refetched.mf_scheme_code == "120323"
    assert refetched.sharpe_at_pick == 1.85
