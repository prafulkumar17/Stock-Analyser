"""Theta-burn exit: leave before time decay eats the remaining premium.

With ~40% stops an option is now held for days, not minutes, so decay can
hollow out a position that never touches stop or target.
"""
from datetime import date, datetime, timedelta

import pytest

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import evaluate_exit_option


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)


def _trade(db, *, premium=150.0, theta=-12.0, stop=88.0, target=274.0, **kw):
    fields = dict(
        trade_id="t1", call_id="c1", ticker="NIFTY-24000-CE", direction="BUY",
        status="open", asset_class="option", entry_price=premium,
        quantity=100.0, notional_inr=premium * 100, opened_at=datetime.utcnow(),
        stop_loss=stop, target_price=target,
        option_underlying="NIFTY", option_type="CE", option_strike=24000.0,
        option_expiry=date.today() + timedelta(days=6),
        current_theta=theta, current_delta=0.5, current_underlying_spot=24000.0,
    )
    fields.update(kw)
    t = PaperTrade(**fields)
    db.add(t); db.commit()
    return t


def test_healthy_position_is_not_closed_on_theta(in_memory_db, monkeypatch):
    """6-DTE ATM weekly: theta -12 on a 150 premium is 8%/day. Below the 15%
    threshold, so the trade must be left alone to work."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=-12.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=150.0) is False
    assert t.status == "open"


def test_position_bleeding_faster_than_threshold_is_closed(in_memory_db, monkeypatch):
    """Near expiry the premium decays and theta/premium spikes: -25 on a
    90 premium is 28%/day. Still above the 88 stop, so only the decay rule
    can fire — that position cannot recover; exit."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=-25.0, stop=88.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=90.0) is True
    assert t.status == "closed_theta"
    assert t.exit_price == 90.0
    assert t.realized_pnl_inr == (90.0 - 150.0) * 100.0


def test_threshold_is_configurable(in_memory_db, monkeypatch):
    """Same position, stricter threshold -> now it exits."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.05)
    t = _trade(in_memory_db, premium=150.0, theta=-12.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=150.0) is True
    assert t.status == "closed_theta"


def test_zero_threshold_disables_the_rule(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.0)
    t = _trade(in_memory_db, premium=150.0, theta=-99.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=100.0) is False
    assert t.status == "open"


def test_missing_theta_does_not_exit(in_memory_db, monkeypatch):
    """No Greeks this tick -> we simply can't judge decay. Never guess."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=None)

    assert evaluate_exit_option(in_memory_db, t, current_premium=100.0) is False
    assert t.status == "open"


def test_positive_theta_is_handled_by_magnitude(in_memory_db, monkeypatch):
    """Some feeds report theta unsigned. Burn is about magnitude."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=25.0, stop=88.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=90.0) is True
    assert t.status == "closed_theta"


def test_target_takes_precedence_over_theta(in_memory_db, monkeypatch):
    """A winner at target books as a win, not a decay exit."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=-99.0, target=274.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=300.0) is True
    assert t.status == "closed_target"


def test_stop_takes_precedence_over_theta(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)
    t = _trade(in_memory_db, premium=150.0, theta=-99.0, stop=88.0)

    assert evaluate_exit_option(in_memory_db, t, current_premium=80.0) is True
    assert t.status == "closed_stop"


def test_theta_exit_counts_toward_the_scorecard():
    """Unlike closed_manual, a decay exit is a real strategy outcome."""
    from src.analysis.performance_report import CLOSED_STATUSES
    assert "closed_theta" in CLOSED_STATUSES
