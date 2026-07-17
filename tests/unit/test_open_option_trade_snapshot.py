"""open_option_trade must persist the entry snapshot (Greeks/IV/OI/spot).

These fields drive Phase-2 decision logic (IV-percentile gate, delta sizing,
liquidity gate) and post-hoc audits ("why did this trade lose?"). They are
optional at the open_option_trade level — legacy callers without a snapshot
still work — but production paths always pass one.
"""
from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.chain_fetcher import OptionSnapshot
from src.options.ledger_helpers import open_option_trade


@pytest.fixture(autouse=True)
def _enable_option_trades(monkeypatch):
    monkeypatch.setenv("ENABLE_OPTION_TRADES", "1")


def _seed_option_call(db, *, call_id="c1"):
    expiry = date.today() + timedelta(days=10)
    bc = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        stop_loss=50.0, target_price=200.0,
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(bc); db.commit()
    return bc


def test_open_option_trade_persists_snapshot(in_memory_db):
    bc = _seed_option_call(in_memory_db)
    snap = OptionSnapshot(
        premium=100.0, underlying_spot=23010.5,
        iv=18.5, delta=0.45, gamma=0.0008, theta=-12.3, vega=11.1,
        oi=750000.0, volume=45000.0, bid=99.5, ask=100.5,
    )

    open_option_trade(in_memory_db, bc, premium=100.0, lot_size=50, lots=1,
                      snapshot=snap)

    t = in_memory_db.query(PaperTrade).filter_by(call_id=bc.call_id).one()
    # Entry snapshot stored
    assert t.entry_iv == 18.5
    assert t.entry_delta == 0.45
    assert t.entry_gamma == 0.0008
    assert t.entry_theta == -12.3
    assert t.entry_vega == 11.1
    assert t.entry_oi == 750000.0
    assert t.entry_volume == 45000.0
    assert t.entry_bid == 99.5
    assert t.entry_ask == 100.5
    assert t.entry_underlying_spot == 23010.5
    # current_* seeded with entry values so first ledger render has signal
    assert t.current_iv == 18.5
    assert t.current_delta == 0.45
    assert t.current_theta == -12.3
    assert t.current_underlying_spot == 23010.5


def test_open_option_trade_without_snapshot_leaves_greeks_null(in_memory_db):
    """Backwards compat: legacy callers (snapshot=None) still work; Greeks stay null."""
    bc = _seed_option_call(in_memory_db, call_id="c-no-snap")

    open_option_trade(in_memory_db, bc, premium=100.0, lot_size=50, lots=1)

    t = in_memory_db.query(PaperTrade).filter_by(call_id=bc.call_id).one()
    assert t.entry_iv is None
    assert t.entry_delta is None
    assert t.current_iv is None
    # Core fields still populated
    assert t.entry_price == 100.0
    assert t.quantity == 50.0
