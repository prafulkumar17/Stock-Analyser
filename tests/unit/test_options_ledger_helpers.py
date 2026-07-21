"""Tests for option-specific ledger helpers."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier import trade_guard


@pytest.fixture(autouse=True)
def _enable_option_trades(monkeypatch):
    # These tests exercise the option-OPEN path, gated behind ENABLE_OPTION_TRADES.
    monkeypatch.setenv("ENABLE_OPTION_TRADES", "1")
from src.options.ledger_helpers import (
    open_option_trade, evaluate_exit_option,
    OPTION_STOP_RATIO, OPTION_TARGET_RATIO,
)


@pytest.fixture(autouse=True)
def _clear_trade_guard_buffer():
    trade_guard._REJECTIONS.clear()
    yield
    trade_guard._REJECTIONS.clear()


def _seed_call(
    db, call_id="c-opt-1", direction="BUY", expiry=date(2026, 5, 8),
    stop_loss=72.65, target_price=290.60,
):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction=direction,
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=(expiry - date.today()).days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()
    return c


def test_open_option_trade_rejects_when_stop_loss_missing(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=None)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0
    assert len(trade_guard._REJECTIONS) == 1
    rec = trade_guard._REJECTIONS[0]
    assert rec["asset_class"] == "option"
    assert "stop_loss" in rec["reason"]


def test_open_option_trade_rejects_when_target_price_missing(in_memory_db):
    call = _seed_call(in_memory_db, target_price=None)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0


def test_open_option_trade_persists_stop_loss_and_target(in_memory_db):
    """When both levels are set on the call, they must land on the PaperTrade."""
    call = _seed_call(in_memory_db, stop_loss=72.65, target_price=290.60)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade is not None
    assert trade.stop_loss == 72.65
    assert trade.target_price == 290.60


def test_open_option_trade_refused_when_options_disabled(in_memory_db, monkeypatch):
    """Master switch OFF: no option position opens regardless of a valid call."""
    monkeypatch.setenv("ENABLE_OPTION_TRADES", "0")  # overrides the autouse enable
    call = _seed_call(in_memory_db, stop_loss=72.65, target_price=290.60)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade is None
    assert in_memory_db.query(PaperTrade).count() == 0


def test_open_option_trade_creates_trade(in_memory_db):
    call = _seed_call(in_memory_db)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade.asset_class == "option"
    assert trade.entry_price == 145.30
    assert trade.quantity == 50.0
    assert trade.notional_inr == pytest.approx(145.30 * 50 * 1)
    assert trade.option_underlying == "NIFTY"
    assert trade.option_strike == 23000.0
    assert trade.option_lot_size == 50
    assert trade.option_lots == 1
    assert trade.straddle_id is None
    assert trade.status == "open"


def test_open_option_trade_with_straddle_id(in_memory_db):
    call = _seed_call(in_memory_db, call_id="c-straddle")
    sid = uuid4().hex
    trade = open_option_trade(
        in_memory_db, call,
        premium=200.0, lot_size=50, lots=1, straddle_id=sid,
    )
    assert trade.straddle_id == sid


def test_open_option_trade_idempotent_on_call_id(in_memory_db):
    call = _seed_call(in_memory_db)
    t1 = open_option_trade(in_memory_db, call,
                            premium=145.30, lot_size=50, lots=1)
    t2 = open_option_trade(in_memory_db, call,
                            premium=145.30, lot_size=50, lots=1)
    assert t1.trade_id == t2.trade_id  # same trade returned, not duplicate


def test_evaluate_exit_target_hit(in_memory_db):
    # Stored levels here are set equal to the entry×ratio band (entry=100 →
    # stop=50, target=200) purely so this test keeps exercising target-hit
    # trigger mechanics; open_option_trade rejects None stop/target via
    # trade_guard, so the levels can't be null here (see the fallback test
    # below for the null-levels case).
    call = _seed_call(in_memory_db, stop_loss=50.0, target_price=200.0)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Premium doubled → target hit
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=210.0)
    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 200.0  # closed AT target (entry × 2)
    assert trade.realized_pnl_inr == pytest.approx((200.0 - 100.0) * 50)


def test_evaluate_exit_stop_hit(in_memory_db):
    call = _seed_call(in_memory_db, stop_loss=50.0, target_price=200.0)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Premium halved → stop hit
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=45.0)
    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 50.0  # closed AT stop (entry × 0.5)
    assert trade.realized_pnl_inr == pytest.approx((50.0 - 100.0) * 50)
    assert trade.realized_pnl_inr < 0


def test_evaluate_exit_time_expired(in_memory_db):
    """Position closes on expiry-day-minus-1 at current premium."""
    expiry = date.today() + timedelta(days=1)  # tomorrow → today is expiry-1
    call = _seed_call(in_memory_db, expiry=expiry, stop_loss=50.0, target_price=200.0)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=85.0)
    assert closed is True
    assert trade.status == "closed_time"
    assert trade.exit_price == 85.0  # closed at current
    assert trade.exit_reason == "closed_time"


def test_evaluate_exit_no_trigger_marks_unrealized(in_memory_db):
    expiry = date.today() + timedelta(days=10)  # comfortable buffer
    call = _seed_call(in_memory_db, expiry=expiry, stop_loss=50.0, target_price=200.0)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Modest move neither hits stop nor target
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=120.0)
    assert closed is False
    assert trade.status == "open"
    assert trade.current_price == 120.0
    assert trade.unrealized_pnl_inr == pytest.approx((120.0 - 100.0) * 50)


def _make_option_call(db, **kwargs):
    """Thin alias over `_seed_call` for readability at option-exit call sites."""
    return _seed_call(db, **kwargs)


def _make_open_option_trade(db, entry, stop_loss, target_price, expiry=None):
    """
    Construct an open option PaperTrade directly (bypassing open_option_trade's
    trade_guard, which rejects None stop/target). Used to exercise the ratio
    fallback branch of evaluate_exit_option when stored levels are null.
    """
    if expiry is None:
        expiry = date.today() + timedelta(days=10)
    call_id = f"c-open-{uuid4().hex}"
    _seed_call(db, call_id=call_id, expiry=expiry,
               stop_loss=stop_loss, target_price=target_price)
    trade = PaperTrade(
        trade_id=uuid4().hex, call_id=call_id,
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed",
        generated_by="option_translation",
        notional_inr=entry * 50, entry_price=entry, quantity=50.0,
        stop_loss=stop_loss, target_price=target_price, time_horizon_days=10,
        expires_at=datetime.combine(expiry - timedelta(days=1), datetime.min.time()),
        opened_at=datetime.utcnow(), status="open",
        current_price=entry, unrealized_pnl_inr=0.0,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(trade); db.commit()
    return trade


def test_exit_uses_stored_target_not_ratio(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=80.0, target_price=130.0)  # entry set below
    trade = open_option_trade(db, call, premium=100.0, lot_size=50, lots=1)
    # Stored target 130 (< 2x=200). Ratio logic would NOT close at 135; stored must.
    closed = evaluate_exit_option(db, trade, current_premium=135.0)
    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 130.0


def test_exit_uses_stored_stop_not_ratio(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=90.0, target_price=140.0)
    trade = open_option_trade(db, call, premium=100.0, lot_size=50, lots=1)
    # Stored stop 90 (> 0.5x=50). Ratio logic would NOT close at 88; stored must.
    closed = evaluate_exit_option(db, trade, current_premium=88.0)
    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 90.0


def test_exit_falls_back_to_ratio_when_levels_missing(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=None, target_price=None)
    # open_option_trade rejects None levels via trade_guard, so construct a trade
    # with null levels directly to exercise the fallback branch.
    trade = _make_open_option_trade(db, entry=100.0, stop_loss=None, target_price=None)
    assert evaluate_exit_option(db, trade, current_premium=205.0) is True
    assert trade.exit_price == 200.0  # 2.0x fallback
