"""
The trailing exit on the equity path.

45% of losing trades were up >=0.5% at some point. For closed_stop trades the
gain provably preceded the loss — such a trade ends at its MAE — so a ratchet
would definitively have caught them.

The trail sits between the stop and the time expiry: target and stop keep
priority (if both stop and trail are true, the stop is lower, so booking the
stop is the honest outcome), and it must beat the 5-day timer, which is the
system's single largest capture failure at 130 trades, +35,543 peak, +6 booked.
"""
from datetime import datetime, timedelta

import pytest

import src.notifier.ledger as ledger_mod
from src.data.database import PaperTrade
from src.notifier.ledger import PaperTradeLedger


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(ledger_mod.paper_broker, "mirror_close", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _equity_trail_defaults(monkeypatch):
    monkeypatch.setattr(ledger_mod, "TRAIL_BE_ARM_PCT", 0.5)
    monkeypatch.setattr(ledger_mod, "TRAIL_ARM_PCT", 1.0)
    monkeypatch.setattr(ledger_mod, "TRAIL_KEEP_PCT", 60.0)


def _trade(db, *, direction="BUY", entry=100.0, qty=100.0,
           stop=None, target=None, mfe=None, days_left=5):
    """An open equity position. stop/target default far away so only the trail
    can fire; pass them explicitly to test precedence."""
    if stop is None:
        stop = 1.0 if direction == "BUY" else 9999.0
    if target is None:
        target = 9999.0 if direction == "BUY" else 1.0
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="TEST.NS", direction=direction,
        status="open", asset_class="equity", entry_price=entry, quantity=qty,
        notional_inr=entry * qty, stop_loss=stop, target_price=target,
        opened_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(days=days_left),
        mfe_inr=mfe, mae_inr=0.0,
    )
    db.add(t); db.commit()
    return t


def test_trail_closes_when_price_falls_through_the_floor(in_memory_db):
    """Notional 10,000. Peak +300 (3%) -> floor 180. At 101 the position is
    +100, under the floor, so it exits."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_books_the_live_mark_not_the_floor(in_memory_db):
    """Deliberately more conservative than target/stop, which book at the level.
    Live results should come in slightly BELOW simulation, not above."""
    t = _trade(in_memory_db, mfe=300.0)

    PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert t.exit_price == pytest.approx(101.0)
    assert t.realized_pnl_inr == pytest.approx(100.0)


def test_position_above_the_floor_is_left_open(in_memory_db):
    """Peak +300 -> floor 180. At 102.5 the position is +250, still above."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=102.5)

    assert closed is False
    assert t.status == "open"
    assert t.unrealized_pnl_inr == pytest.approx(250.0)


def test_breakeven_tier_catches_the_sub_arm_collapse(in_memory_db):
    """Peak +80 (0.8%) arms breakeven but not the trail. Falling to entry exits
    at 0 instead of riding down to the stop for a full loss."""
    t = _trade(in_memory_db, mfe=80.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=100.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(0.0)


def test_trade_that_never_armed_is_untouched(in_memory_db):
    """Peak +30 (0.3%) is below both thresholds — the hard stop owns it."""
    t = _trade(in_memory_db, mfe=30.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is False
    assert t.status == "open"


def test_never_green_trade_is_untouched(in_memory_db):
    t = _trade(in_memory_db, mfe=-500.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is False
    assert t.status == "open"


def test_null_mfe_is_untouched(in_memory_db):
    """Older trades predate excursion tracking."""
    t = _trade(in_memory_db, mfe=None)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is False
    assert t.status == "open"


def test_target_wins_over_the_trail(in_memory_db):
    """closed_target already captures 83% of its peak — it must keep priority."""
    t = _trade(in_memory_db, mfe=300.0, target=105.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=106.0)

    assert closed is True
    assert t.status == "closed_target"


def test_stop_wins_over_the_trail(in_memory_db):
    """When both fire the stop is the lower price, so booking it is honest."""
    t = _trade(in_memory_db, mfe=300.0, stop=99.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is True
    assert t.status == "closed_stop"


def test_trail_beats_the_time_expiry(in_memory_db):
    """The 5-day timer is the largest capture failure in the ledger: 130 trades,
    +35,543 peak, +6 booked. An armed trail must resolve first."""
    t = _trade(in_memory_db, mfe=300.0, days_left=0)
    t.expires_at = datetime.utcnow() - timedelta(seconds=1)
    in_memory_db.commit()

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_works_for_a_short(in_memory_db):
    """mfe_inr is stored as direction-aware P&L, so SELL needs no branching.
    Entry 100, price 99 -> +100 P&L for a short. Peak +300 -> floor 180."""
    t = _trade(in_memory_db, direction="SELL", mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(100.0)


def test_trail_works_for_reverse(in_memory_db):
    """REVERSE is priced as a short by _pnl_inr, so it takes the same path."""
    t = _trade(in_memory_db, direction="REVERSE", mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_both_tiers_disabled_restores_old_behaviour(in_memory_db, monkeypatch):
    monkeypatch.setattr(ledger_mod, "TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(ledger_mod, "TRAIL_ARM_PCT", 0.0)
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is False
    assert t.status == "open"


def test_excursion_still_updates_before_the_trail_check(in_memory_db):
    """A new high must raise the floor on the same tick that observes it."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=110.0)

    assert closed is False
    assert t.mfe_inr == pytest.approx(1000.0)
