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

    from src.notifier.ledger import _risk_based_quantity

    assert trade.call_id == "c1"
    assert trade.ticker == "TCS.NS"
    assert trade.direction == "BUY"
    assert trade.entry_price == 3800.0
    # Risk-based sizing: qty derived from the (entry, stop) distance, notional
    # is qty * entry (no longer a flat TRADE_SIZE_INR).
    expected_qty = _risk_based_quantity(3800.0, trade.stop_loss)
    assert trade.quantity == expected_qty
    assert trade.notional_inr == pytest.approx(expected_qty * 3800.0, rel=1e-9)
    assert trade.tier == 1
    assert trade.conflict_bucket == "Confirmed"
    assert trade.sector == "IT"
    assert trade.status == "open"


def test_open_trade_repairs_missing_stop_loss(in_memory_db):
    """A BUY with no stop gets one derived below the fill; valid target kept."""
    call = _seed_call(in_memory_db, direction="BUY", stop_loss=None, target_price=3900.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is not None
    assert trade.target_price == 3900.0                 # valid target preserved
    assert trade.stop_loss == round(3800.0 * 0.97, 2)   # stop derived below fill
    assert trade.stop_loss < 3800.0


def test_open_trade_repairs_missing_target(in_memory_db):
    """A BUY with no target gets one derived above the fill; valid stop kept."""
    call = _seed_call(in_memory_db, direction="BUY", stop_loss=3700.0, target_price=None)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is not None
    assert trade.stop_loss == 3700.0                      # valid stop preserved
    assert trade.target_price == round(3800.0 * 1.06, 2)  # target derived above fill
    assert trade.target_price > 3800.0


def test_open_trade_idempotent_on_duplicate_call(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    t1 = ledger.open_trade(call, current_price=3800.0)
    t2 = ledger.open_trade(call, current_price=3800.0)
    assert t1.trade_id == t2.trade_id  # same trade returned, not duplicate


def test_open_trade_repairs_buy_with_target_below_fill(in_memory_db):
    """A BUY whose target sits at/below the actual fill is repaired, not dropped:
    the wrong-side target is re-derived above the fill, the valid (below-fill)
    stop is preserved. Mirrors the real AUTOAXLES/M&M bug (stop==target below
    the fill price 1731.1)."""
    call = _seed_call(in_memory_db, direction="BUY",
                      stop_loss=1692.5, target_price=1692.5)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=1731.1)

    assert trade is not None
    assert trade.stop_loss == 1692.5            # valid BUY stop preserved (below fill)
    assert trade.target_price > 1731.1          # wrong-side target re-derived above fill
    assert trade.target_price == round(1731.1 * 1.06, 2)


def test_open_trade_repairs_sell_with_target_above_fill(in_memory_db):
    """A SELL whose target is at/above the fill is repaired below the fill."""
    call = _seed_call(in_memory_db, direction="SELL",
                      stop_loss=3860.0, target_price=3850.0)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade is not None
    assert trade.stop_loss == 3860.0            # valid SELL stop preserved (above fill)
    assert trade.target_price < 3800.0          # re-derived below fill
    assert trade.target_price == round(3800.0 * 0.94, 2)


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
    # BUY P&L = (exit - entry) * actual (risk-based) quantity
    assert trade.realized_pnl_inr == pytest.approx(
        (3850.0 - 3800.0) * trade.quantity, rel=1e-6)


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
    # P&L = (target - entry) * actual (risk-based) quantity
    assert trade.realized_pnl_inr == pytest.approx(
        (3900.0 - 3800.0) * trade.quantity, rel=1e-6)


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
