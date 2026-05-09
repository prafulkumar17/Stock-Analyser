"""End-to-end: instant_emit_job + paper_broker mirror."""
from datetime import datetime
from unittest.mock import patch

import pytest

from src.brain.schemas import Article
from src.data.database import (
    BrainCall, PaperTrade, SandboxOrder,
)
from src.notifier.ledger import PaperTradeLedger


def _seed_brain_call(db, *, ticker="RELIANCE.NS", direction="BUY",
                     conviction=0.8, tier_conflict="Confirmed"):
    call = BrainCall(
        call_id="c1", article_id="a1", ticker=ticker, direction=direction,
        entry_price="2500", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict=tier_conflict, conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]",
        per_asset_snapshot_json="{}", thesis_id="t1",
        emit_market_state="open", data_freshness="fresh", hour_bucket=12345,
    )
    db.add(call); db.commit()
    return call


def test_open_trade_writes_sandbox_order_when_mirror_enabled(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "abc"}})

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)

    trades = in_memory_db.query(PaperTrade).all()
    orders = in_memory_db.query(SandboxOrder).all()
    assert len(trades) == 1
    assert len(orders) == 1
    assert orders[0].status == "sent"
    assert orders[0].action == "open"
    assert orders[0].trade_id == trades[0].trade_id


def test_open_trade_local_succeeds_when_mirror_fails(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    def raising(**kw):
        raise RuntimeError("upstox down")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        raising)

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)  # MUST NOT RAISE

    trades = in_memory_db.query(PaperTrade).all()
    orders = in_memory_db.query(SandboxOrder).all()
    assert len(trades) == 1  # local trade still committed
    assert len(orders) == 1
    assert orders[0].status == "error"


def test_open_trade_does_nothing_when_mirror_disabled(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)

    assert in_memory_db.query(PaperTrade).count() == 1
    assert in_memory_db.query(SandboxOrder).count() == 0
