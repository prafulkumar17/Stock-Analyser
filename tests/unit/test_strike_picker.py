"""Tests for strike, sector→underlying, and horizon→expiry helpers."""
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from src.options.strike_picker import (
    pick_atm_strike, underlying_for_sector, pick_expiry,
    NIFTY_STRIKE_INTERVAL, BANKNIFTY_STRIKE_INTERVAL,
)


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
