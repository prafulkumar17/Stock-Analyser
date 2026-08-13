"""
The trailing exit on the option path.

Live evidence from 2026-08-13: six legs closed by the 15:15 EOD rule had a
combined peak of +20,815 and booked -1,185 — 22,000 of giveback in one session.

    NIFTY-24300-CE   peak +7,060   booked +4,080
    NIFTY-24350-CE   peak +5,045   booked +2,235
    NIFTY-24500-PE   peak +4,415   booked -1,270
    NIFTY-24450-PE   peak +3,490   booked -1,810
    NIFTY-24350-PE   peak   +605   booked -3,565
    NIFTY-24400-CE   peak   +200   booked   -855

The trail sits after the stop and before theta, expiry-minus-1 and EOD.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import evaluate_exit_option


IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _theta_off(monkeypatch):
    """Production disables theta; isolate the trail from it."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.0)


def _ist_today_at(hh, mm):
    """IST wall-clock time on TODAY's date.

    Must stay on today's date, not a hardcoded one: the expiry-day-minus-1 rule
    reads `date.today()` directly and is NOT redirected by pinning `_now_ist`.
    A fixed base date plus a relative `dte` would drift into that rule as the
    real calendar advances, and these tests would start failing on a date
    nobody changed anything on.
    """
    return datetime.combine(date.today(), time(hh, mm), tzinfo=IST)


@pytest.fixture(autouse=True)
def _mid_session(monkeypatch):
    """Pin to 11:00 IST today.

    Without this, expiry-week positions are force-closed after 15:15 IST and
    these tests would pass or fail depending on the time of day the suite runs.
    """
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(11, 0))


@pytest.fixture(autouse=True)
def _option_trail_defaults(monkeypatch):
    monkeypatch.setattr(helpers, "OPTION_TRAIL_BE_ARM_PCT", 5.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_ARM_PCT", 10.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_KEEP_PCT", 50.0)


def _trade(db, *, premium=100.0, qty=100.0, mfe=None, dte=30,
           stop=1.0, target=9999.0):
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="NIFTY-24500-CE", direction="BUY",
        status="open", asset_class="option", entry_price=premium, quantity=qty,
        notional_inr=premium * qty, stop_loss=stop, target_price=target,
        opened_at=datetime.utcnow(),
        option_underlying="NIFTY", option_type="CE", option_strike=24500.0,
        option_expiry=date.today() + timedelta(days=dte),
        mfe_inr=mfe, mae_inr=0.0, current_theta=-5.0,
    )
    db.add(t); db.commit()
    return t


def test_trail_closes_an_option_that_gave_back_its_peak(in_memory_db):
    """Notional 10,000. Peak +3,000 (30%) -> floor 1,500. At premium 110 the
    position is +1,000, under the floor."""
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.exit_price == pytest.approx(110.0)


def test_option_above_the_floor_is_left_open(in_memory_db):
    """Peak +3,000 -> floor 1,500. At premium 120 it is +2,000, still above."""
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=120.0)

    assert closed is False
    assert t.status == "open"


def test_equity_scale_move_does_not_arm_the_option_trail(in_memory_db):
    """1% of notional would arm the equity trail; options need 10%."""
    t = _trade(in_memory_db, mfe=100.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.5)

    assert closed is False
    assert t.status == "open"


def test_option_breakeven_tier_arms_at_five_percent(in_memory_db):
    """Peak +800 (8%) arms breakeven but not the 10% trail."""
    t = _trade(in_memory_db, mfe=800.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(0.0)


def test_target_wins_over_the_option_trail(in_memory_db):
    t = _trade(in_memory_db, mfe=3000.0, target=150.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=160.0)

    assert closed is True
    assert t.status == "closed_target"


def test_stop_wins_over_the_option_trail(in_memory_db):
    t = _trade(in_memory_db, mfe=3000.0, stop=105.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=104.0)

    assert closed is True
    assert t.status == "closed_stop"


def test_trail_beats_the_expiry_minus_one_close(in_memory_db):
    """An armed trail resolves before the terminal-window rule."""
    t = _trade(in_memory_db, mfe=3000.0, dte=1)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_beats_the_eod_close(in_memory_db, monkeypatch):
    """The 08-13 case: expiry week, past 15:15, position off its peak. The
    trail should own the exit rather than the EOD sweep."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(15, 20))
    t = _trade(in_memory_db, mfe=3000.0, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_eod_still_fires_when_the_trail_is_not_armed(in_memory_db, monkeypatch):
    """The trail must not shadow the EOD rule for a position that never ran."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(15, 20))
    t = _trade(in_memory_db, mfe=100.0, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=99.0)

    assert closed is True
    assert t.status == "closed_eod"


def test_null_mfe_option_is_untouched(in_memory_db):
    """15 option rows predate excursion tracking."""
    t = _trade(in_memory_db, mfe=None)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=90.0)

    assert closed is False
    assert t.status == "open"


def test_option_trail_disabled_with_zero(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "OPTION_TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_ARM_PCT", 0.0)
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is False
    assert t.status == "open"
