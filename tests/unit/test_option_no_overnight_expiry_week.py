"""
Long options are not held overnight inside expiry week.

The single largest option loss in the ledger:

    NIFTY 24600 CE  entry 175.00  delta 0.5694  theta -13.46
    opened 2026-08-06 09:40 IST, closed 2026-08-07 12:20 IST  (26.7h)
    NIFTY 24,635.6 -> 24,535.35   = -100 pts = -0.41%
    premium 175 -> 111.34         = -36%      = -6,366 INR

A 0.41% move in the index took 36% of the premium, because delta x spot/entry
is ~80x leverage. Widening the stop is the wrong lever: at 1.0x daily ATR, 15
of 42 real legs land on the 10% floor, which is a 90% loss stop, and the four
losing stop-outs would roughly double.

What actually cost the money was carrying that leverage through a session
break — an overnight gap plus a night of theta, neither of which a stop can
protect against. So inside expiry week the position is flattened before the
close instead.
"""
from datetime import date, datetime, timedelta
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
    """Isolate the EOD rule from the theta rule."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.0)


def _at(hh, mm):
    """A Wednesday at the given IST wall-clock time."""
    return datetime(2026, 8, 12, hh, mm, tzinfo=IST)


def _trade(db, *, dte, premium=175.0):
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="NIFTY-24600-CE", direction="BUY",
        status="open", asset_class="option", entry_price=premium,
        quantity=100.0, notional_inr=premium * 100, opened_at=datetime.utcnow(),
        stop_loss=1.0, target_price=9999.0,      # unreachable: isolate the rule
        option_underlying="NIFTY", option_type="CE", option_strike=24600.0,
        option_expiry=date(2026, 8, 12) + timedelta(days=dte),
        current_theta=-13.46, current_delta=0.5694,
        current_underlying_spot=24635.6,
    )
    db.add(t); db.commit()
    return t


def test_expiry_week_position_is_closed_before_the_bell(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=170.0)

    assert closed is True
    assert t.status == "closed_eod"
    assert t.exit_price == pytest.approx(170.0), "must book the live premium"


def test_expiry_week_position_is_left_alone_mid_session(in_memory_db, monkeypatch):
    """The rule is about the session break, not about the position."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(11, 0))
    t = _trade(in_memory_db, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=170.0)

    assert closed is False
    assert t.status == "open"


def test_far_dated_option_may_be_held_overnight(in_memory_db, monkeypatch):
    """Outside expiry week the decay and pin risk are ordinary — keep it."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=30)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=170.0)

    assert closed is False
    assert t.status == "open"


def test_the_nifty_24600_ce_loss_is_cut_at_the_close(in_memory_db, monkeypatch):
    """Regression for the -6,366 trade: it was opened 09:40 on 08-06 with the
    08-11 expiry (5 DTE) and carried overnight. It must now close on day one."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=5)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=168.0)

    assert closed is True
    assert t.status == "closed_eod"
    # Booked at -4% on day one instead of -36% the next afternoon.
    assert t.realized_pnl_inr == pytest.approx((168.0 - 175.0) * 100.0)


def test_target_still_wins_over_the_eod_close(in_memory_db, monkeypatch):
    """A position already at target should book the target, not the EOD price."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=3)
    t.target_price = 200.0
    in_memory_db.commit()

    closed = evaluate_exit_option(in_memory_db, t, current_premium=210.0)

    assert closed is True
    assert t.status == "closed_target"


def test_rule_can_be_disabled_with_zero(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "OPTION_EOD_CLOSE_DTE", 0)
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=170.0)

    assert closed is False
    assert t.status == "open"


def test_eod_close_counts_towards_the_strategy_scorecard():
    """Unlike closed_manual / closed_reverse_bugfix, this is a rule the
    strategy follows — its outcomes must show up in the performance report."""
    from src.analysis.performance_report import CLOSED_STATUSES
    assert "closed_eod" in CLOSED_STATUSES


def test_option_without_an_expiry_is_not_force_closed(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "_now_ist", lambda: _at(15, 20))
    t = _trade(in_memory_db, dte=3)
    t.option_expiry = None
    in_memory_db.commit()

    closed = evaluate_exit_option(in_memory_db, t, current_premium=170.0)

    assert closed is False
    assert t.status == "open"
