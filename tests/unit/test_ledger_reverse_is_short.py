"""
REVERSE trades are shorts and must be exited like shorts.

`ledger._pnl_inr` has always priced REVERSE as a short — profit when the price
falls. But the four level/exit helpers treated it as "not a real direction" and
skipped it, so a REVERSE opened with long-shaped levels (stop BELOW entry,
target ABOVE entry) and `evaluate_exit` never matched it at all. The position
ran unbounded until `expires_at`.

Ledger evidence at the time these tests were written: 75 of 77 REVERSE trades
carried a stop below entry, 43 of 45 closed ones were priced short while
carrying long levels, and the direction lost 9,128 INR against BUY's +1,507.
"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall
from src.notifier.ledger import (
    PaperTradeLedger,
    _clamp_levels,
    _ensure_oriented_levels,
    _orient_levels_by_direction,
)


def _seed_call(db, call_id="rv1", ticker="DEEPINDS.NS", direction="REVERSE",
               stop_loss=432.0, target_price=565.0, time_horizon_days=5):
    c = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="market", entry_window="now", stop_loss=stop_loss,
        target_price=target_price, time_horizon_days=time_horizon_days,
        reasoning="r", tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


# ---------- level helpers ----------

def test_clamp_levels_orients_reverse_short_shaped():
    """fill 500: a short's stop belongs ABOVE the fill, target BELOW."""
    stop, target = _clamp_levels("REVERSE", 500.0, 560.0, 450.0)
    assert stop == pytest.approx(515.0)    # 500 * (1 + 0.03)
    assert target == pytest.approx(470.0)  # 500 * (1 - 0.06)


def test_orient_levels_swaps_inverted_reverse_pair():
    """Brain hands back support-as-stop / resistance-as-target for a short."""
    stop, target = _orient_levels_by_direction("REVERSE", 500.0, 460.0, 550.0)
    assert stop == 550.0    # resistance becomes the stop
    assert target == 460.0  # support becomes the target


def test_ensure_oriented_levels_repairs_reverse_to_short_shape():
    """Both levels on the wrong side of the fill get re-derived, not dropped."""
    stop, target = _ensure_oriented_levels("REVERSE", 500.0, 460.0, 550.0)
    assert stop > 500.0
    assert target < 500.0


def test_ensure_oriented_levels_repairs_missing_reverse_stop():
    stop, target = _ensure_oriented_levels("REVERSE", 500.0, None, 470.0)
    assert stop == pytest.approx(515.0)    # 500 * (1 + 0.03)
    assert target == pytest.approx(470.0)  # already correct, preserved


# ---------- open ----------

def test_open_reverse_trade_gets_short_shaped_levels(in_memory_db):
    call = _seed_call(in_memory_db)
    trade = PaperTradeLedger(in_memory_db).open_trade(call, current_price=506.50)

    assert trade.stop_loss > trade.entry_price, "short stop must sit above entry"
    assert trade.target_price < trade.entry_price, "short target must sit below entry"


# ---------- exit ----------

def test_reverse_stops_out_when_price_rises(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)

    closed = ledger.evaluate_exit(trade, current_price=trade.stop_loss + 1.0)

    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.realized_pnl_inr < 0


def test_reverse_hits_target_when_price_falls(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)

    closed = ledger.evaluate_exit(trade, current_price=trade.target_price - 1.0)

    assert closed is True
    assert trade.status == "closed_target"
    assert trade.realized_pnl_inr > 0


def test_reverse_inside_its_band_stays_open_and_marks_short(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)

    closed = ledger.evaluate_exit(trade, current_price=510.0)

    assert closed is False
    assert trade.status == "open"
    assert trade.unrealized_pnl_inr < 0, "price up on a short is a loss"


def test_reverse_that_runs_against_us_never_books_a_profit(in_memory_db):
    """
    Regression for the exact ledger case: DEEPINDS.NS REVERSE, entry 506.50,
    price ran UP to 598.00. Under the bug this closed at -1,739 only because
    `expires_at` fired; with a long-shaped stop below entry it would otherwise
    have "stopped out" at 432 and booked a fabricated PROFIT.
    """
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)

    ledger.evaluate_exit(trade, current_price=598.00)

    assert trade.status != "open"
    assert trade.realized_pnl_inr < 0, (
        "a short whose underlying rose 18% must not book a profit"
    )


def test_reverse_does_not_close_instantly_at_open_price(in_memory_db):
    """Levels must straddle the fill — neither side may trigger at entry."""
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)

    assert ledger.evaluate_exit(trade, current_price=506.50) is False
    assert trade.status == "open"


def test_time_exit_still_applies_to_reverse(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=506.50)
    trade.expires_at = datetime.utcnow() - timedelta(days=1)
    in_memory_db.commit()

    assert ledger.evaluate_exit(trade, current_price=507.0) is True
    assert trade.status == "closed_time"
