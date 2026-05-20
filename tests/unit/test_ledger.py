"""Tests for PaperTradeLedger — open/close/MTM logic."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier import trade_guard
from src.notifier.ledger import (
    PaperTradeLedger, TRADE_SIZE_INR,
)


@pytest.fixture(autouse=True)
def _clear_trade_guard_buffer():
    trade_guard._REJECTIONS.clear()
    yield
    trade_guard._REJECTIONS.clear()


def _seed_call(db, call_id="c1", ticker="TCS.NS", direction="BUY",
               stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
               tier=1, conflict="Confirmed", sector="IT"):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="market", entry_window="now", stop_loss=stop_loss,
        target_price=target_price, time_horizon_days=time_horizon_days,
        reasoning="r", tier_depth=tier, tier_conflict=conflict, conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


def test_open_trade_creates_paper_trade_row(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade.call_id == "c1"
    assert trade.ticker == "TCS.NS"
    assert trade.direction == "BUY"
    assert trade.notional_inr == TRADE_SIZE_INR
    assert trade.entry_price == 3800.0
    assert trade.quantity == TRADE_SIZE_INR / 3800.0
    assert trade.tier == 1
    assert trade.conflict_bucket == "Confirmed"
    assert trade.sector == "IT"
    assert trade.status == "open"


def test_open_trade_rejects_when_stop_loss_missing(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=None)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is None
    # No row should have been inserted.
    assert in_memory_db.query(PaperTrade).count() == 0
    # Rejection buffered for the next flush.
    assert len(trade_guard._REJECTIONS) == 1
    rec = trade_guard._REJECTIONS[0]
    assert rec["asset_class"] == "equity"
    assert rec["ticker"] == "TCS.NS"
    assert "stop_loss" in rec["reason"]


def test_open_trade_rejects_when_target_price_missing(in_memory_db):
    call = _seed_call(in_memory_db, target_price=None)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0
    assert len(trade_guard._REJECTIONS) == 1
    assert "target_price" in trade_guard._REJECTIONS[0]["reason"]


def test_open_trade_idempotent_on_duplicate_call(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    t1 = ledger.open_trade(call, current_price=3800.0)
    t2 = ledger.open_trade(call, current_price=3800.0)
    assert t1.trade_id == t2.trade_id  # same trade returned, not duplicate


def test_open_trade_rejects_buy_with_target_at_or_below_fill(in_memory_db):
    """A BUY whose target sits at/below the actual fill price 'hits target'
    instantly and books a guaranteed loss. Reject it.

    Mirrors the real AUTOAXLES/M&M bug: stop == target, both below the price
    the trade actually opened at (1731.1)."""
    call = _seed_call(in_memory_db, direction="BUY",
                      stop_loss=1692.5, target_price=1692.5)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=1731.1)

    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0
    assert len(trade_guard._REJECTIONS) == 1
    assert "orient" in trade_guard._REJECTIONS[0]["reason"].lower()


def test_open_trade_rejects_sell_with_target_at_or_above_fill(in_memory_db):
    """A SELL needs target below the fill; a target above it is an instant loss."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3860.0, target_price=3850.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0
    assert len(trade_guard._REJECTIONS) == 1


def test_open_trade_opens_correctly_oriented_sell(in_memory_db):
    """A correctly-oriented SELL (target < fill < stop) still opens."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is not None
    assert trade.stop_loss == 3900.0
    assert trade.target_price == 3700.0


def test_open_trade_salvages_clean_inversion(in_memory_db):
    """A cleanly-inverted BUY (target < fill < stop) is swapped to valid and opens."""
    call = _seed_call(in_memory_db, direction="BUY",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is not None
    assert trade.stop_loss == 3700.0    # swapped below fill
    assert trade.target_price == 3900.0  # swapped above fill


def test_close_for_thesis_exit_uses_current_price_and_reason(in_memory_db):
    """thesis-driven EXIT closes at current price with closed_thesis_exit reason."""
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    ledger.close_for_thesis_exit(trade, current_price=3850.0)

    assert trade.status == "closed_thesis_exit"
    assert trade.exit_reason == "closed_thesis_exit"
    assert trade.exit_price == 3850.0
    # BUY P&L = (3850 - 3800) * (10000 / 3800) = 131.58
    assert trade.realized_pnl_inr == pytest.approx(131.58, rel=0.01)


def test_close_for_thesis_exit_noop_on_already_closed(in_memory_db):
    """Defensive: closing an already-closed trade does nothing."""
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)
    ledger.close_for_thesis_exit(trade, current_price=3850.0)
    first_pnl = trade.realized_pnl_inr

    ledger.close_for_thesis_exit(trade, current_price=4000.0)

    assert trade.realized_pnl_inr == first_pnl  # unchanged


def test_evaluate_exit_target_hit_for_buy(in_memory_db):
    call = _seed_call(in_memory_db, target_price=3900.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3920.0)

    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 3900.0  # closed AT the target, not at 3920
    assert trade.exit_reason == "closed_target"
    # P&L = (3900 - 3800) * (10000 / 3800) = 263.16
    assert trade.realized_pnl_inr == pytest.approx(263.16, rel=0.01)


def test_evaluate_exit_stop_hit_for_buy(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3680.0)

    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 3700.0
    # P&L = (3700 - 3800) * qty = negative
    assert trade.realized_pnl_inr < 0


def test_evaluate_exit_no_trigger(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=3700.0, target_price=3900.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3850.0)

    assert closed is False
    assert trade.status == "open"
    # MTM updated
    assert trade.current_price == 3850.0
    assert trade.unrealized_pnl_inr > 0  # 3850 > 3800 entry on BUY


def test_evaluate_exit_time_expired(in_memory_db):
    call = _seed_call(in_memory_db, time_horizon_days=5)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    # Force expires_at to be in the past
    trade.expires_at = datetime.utcnow() - timedelta(days=1)
    in_memory_db.commit()

    closed = ledger.evaluate_exit(trade, current_price=3850.0)

    assert closed is True
    assert trade.status == "closed_time"
    assert trade.exit_price == 3850.0  # close at current
    # Small profit since 3850 > 3800 entry
    assert trade.realized_pnl_inr > 0


def test_evaluate_exit_sell_position_target(in_memory_db):
    """SELL: target_price < entry_price; trigger when current_price <= target."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3680.0)

    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 3700.0
    # SELL profit: (entry - exit) * qty
    assert trade.realized_pnl_inr > 0


def test_evaluate_exit_sell_position_stop(in_memory_db):
    """SELL: stop_loss > entry_price; trigger when current_price >= stop."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3900.0, target_price=3700.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    closed = ledger.evaluate_exit(trade, current_price=3920.0)

    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 3900.0
    assert trade.realized_pnl_inr < 0  # loss on SELL when price rose


def test_close_trade_for_reverse(in_memory_db):
    """REVERSE call from brain triggers immediate close at current price."""
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    ledger.close_for_reverse(trade, current_price=3850.0)

    assert trade.status == "closed_reverse"
    assert trade.exit_price == 3850.0
    assert trade.exit_reason == "closed_reverse"
