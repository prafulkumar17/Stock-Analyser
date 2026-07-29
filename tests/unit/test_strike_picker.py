"""Tests for strike, sector→underlying, and horizon→expiry helpers."""
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from src.options.strike_picker import (
    pick_atm_strike, underlying_for_sector, pick_expiry, strike_interval_for,
    NIFTY_STRIKE_INTERVAL, BANKNIFTY_STRIKE_INTERVAL,
)


@pytest.mark.parametrize("underlying, expected", [
    ("NIFTY", 50),
    ("BANKNIFTY", 100),
    ("MCX_GOLDM", 100),
    ("MCX_CRUDEOILM", 10),
])
def test_strike_interval_for_known_underlyings(underlying, expected):
    """Callers need the interval to judge whether a spot drift moved the ATM strike."""
    assert strike_interval_for(underlying) == expected


def test_strike_interval_for_unknown_underlying_falls_back_to_nifty():
    assert strike_interval_for("XYZ") == NIFTY_STRIKE_INTERVAL


@pytest.mark.parametrize("underlying, spot, expected", [
    ("NIFTY",         23042.50, 23050),    # rounds up (closer to 23050)
    ("NIFTY",         23024.99, 23000),    # rounds down
    ("NIFTY",         23025.00, 23000),    # banker's rounding (exactly halfway → even)
    ("NIFTY",         23025.01, 23050),    # just over halfway → up
    ("BANKNIFTY",     49520.0,  49500),    # rounds down
    ("BANKNIFTY",     49570.0,  49600),    # rounds up
    ("BANKNIFTY",     49550.0,  49600),    # banker's rounding
    ("MCX_GOLDM",     65043.0,  65000),    # ₹100 interval, rounds down
    ("MCX_GOLDM",     65071.0,  65100),    # ₹100 interval, rounds up
    ("MCX_CRUDEOILM", 6543.0,   6540),     # ₹10 interval
    ("MCX_CRUDEOILM", 6546.0,   6550),     # ₹10 interval, rounds up
])
def test_pick_atm_strike(underlying, spot, expected):
    assert pick_atm_strike(underlying, spot) == expected


@pytest.mark.parametrize("sector, expected", [
    ("Banking",   "BANKNIFTY"),
    ("IT",        "NIFTY"),
    ("Energy",    "NIFTY"),
    ("Pharma",    "NIFTY"),
    ("Auto",      "NIFTY"),
    ("FMCG",      "NIFTY"),
    ("Metals",    "NIFTY"),
    ("Other",     "NIFTY"),
    ("Commodities", None),     # skip — no MCX index option
])
def test_underlying_for_sector(sector, expected):
    assert underlying_for_sector(sector) == expected


def test_pick_expiry_short_horizon_picks_weekly():
    """time_horizon_days=5 today=Mon → next Thursday (3 days away)."""
    today = date(2026, 5, 4)  # Monday
    available = [
        date(2026, 5, 7),    # Thursday this week
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=5, today=today)
    assert exp == date(2026, 5, 7)


def test_pick_expiry_medium_horizon_picks_biweekly():
    """time_horizon_days=12 → second Thursday from now."""
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 7),
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=12, today=today)
    assert exp == date(2026, 5, 28)  # earliest expiry >= today+12 = May 16


def test_pick_expiry_long_horizon_picks_monthly():
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 7),
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=25, today=today)
    assert exp == date(2026, 5, 28)


def test_pick_expiry_horizon_exceeds_longest_returns_longest():
    today = date(2026, 5, 4)
    available = [date(2026, 5, 7), date(2026, 5, 14)]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=120, today=today)
    assert exp == date(2026, 5, 14)


def test_pick_expiry_no_available_returns_none():
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=[]):
        exp = pick_expiry("NIFTY", time_horizon_days=5, today=date(2026, 5, 4))
    assert exp is None


def test_pick_expiry_commodity_skips_weekly_bias_at_short_horizon():
    """
    Demonstrates the divergence between equity short-horizon weekly bias and
    commodity 'always earliest >= target' logic.

    With available = [May 7, May 28] and horizon=4:
      - Equity (NIFTY) short-horizon (≤5) branch picks May 7 — earliest
        strictly after today.
      - Commodity (MCX_GOLDM) computes target = today+4 = May 8 → skips May 7
        (because May 7 < May 8) → picks May 28.

    Before the new branch is added, MCX_GOLDM would fall into the equity
    short-horizon code and incorrectly pick May 7 — this test catches that.
    """
    today = date(2026, 5, 4)
    available = [date(2026, 5, 7), date(2026, 5, 28)]

    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        equity_exp = pick_expiry("NIFTY", time_horizon_days=4, today=today)
        commodity_exp = pick_expiry("MCX_GOLDM", time_horizon_days=4, today=today)

    assert equity_exp == date(2026, 5, 7)        # equity weekly bias
    assert commodity_exp == date(2026, 5, 28)    # commodity skips weekly


def test_pick_expiry_commodity_long_horizon_picks_earliest_monthly():
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 5),
        date(2026, 6, 5),
        date(2026, 7, 7),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("MCX_CRUDEOILM", time_horizon_days=20, today=today)
    # earliest expiry >= today + 20 = May 24 → June 5
    assert exp == date(2026, 6, 5)


def test_pick_expiry_commodity_horizon_exceeds_returns_longest():
    today = date(2026, 5, 4)
    available = [date(2026, 5, 5), date(2026, 6, 5)]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("MCX_GOLDM", time_horizon_days=180, today=today)
    assert exp == date(2026, 6, 5)
