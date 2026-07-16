"""Tests for src/options/levels.py — greek-aware option stop/target formula."""
import pytest

from src.options.levels import (
    compute_option_levels,
    default_atr_pct_for_underlying,
)


# --------------------------------------------------------------------------- #
# default_atr_pct_for_underlying
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("underlying,expected", [
    ("NIFTY", 0.010),
    ("BANKNIFTY", 0.013),
    ("MCX_CRUDEOIL", 0.025),
    ("MCX_CRUDEOILM", 0.025),
    ("MCX_GOLD", 0.008),
    ("MCX_GOLDM", 0.008),
    ("MCX_SILVER", 0.015),
    ("MCX_COPPER", 0.015),
])
def test_default_atr_pct_known_underlyings(underlying, expected):
    assert default_atr_pct_for_underlying(underlying) == pytest.approx(expected)


def test_default_atr_pct_unknown_underlying_returns_fallback():
    """Unknown underlyings get a moderate 1.5% default."""
    assert default_atr_pct_for_underlying("XYZ_UNKNOWN") == pytest.approx(0.015)


def test_default_atr_pct_none_returns_fallback():
    assert default_atr_pct_for_underlying(None) == pytest.approx(0.015)


# --------------------------------------------------------------------------- #
# compute_option_levels — greek-aware path
# --------------------------------------------------------------------------- #

def test_greek_aware_atm_call():
    """Standard ATM call: delta=0.5, ATR 1% → stop ≈ entry*0.9925, target ≈ entry*1.0125."""
    stop, target = compute_option_levels(
        entry=100.0, delta=0.5, underlying_atr_pct=0.01,
    )
    # stop  = 100 * (1 - 1.5 * 0.01 * 0.5) = 100 * 0.9925 = 99.25
    # target = 100 * (1 + 2.5 * 0.01 * 0.5) = 100 * 1.0125 = 101.25
    assert stop == pytest.approx(99.25)
    assert target == pytest.approx(101.25)


def test_greek_aware_high_volatility_underlying():
    """Crude oil 2.5% ATR, delta 0.5: stop = 100*(1 - 1.5*0.025*0.5)=100*0.98125, target=100*(1+2.5*0.025*0.5)=103.125."""
    stop, target = compute_option_levels(
        entry=100.0, delta=0.5, underlying_atr_pct=0.025,
    )
    assert stop == pytest.approx(98.125)
    assert target == pytest.approx(103.125)


def test_greek_aware_negative_delta_put_uses_absolute_value():
    """Put option has delta ≈ -0.5; formula should use |delta|."""
    stop_put, target_put = compute_option_levels(
        entry=100.0, delta=-0.5, underlying_atr_pct=0.01,
    )
    stop_call, target_call = compute_option_levels(
        entry=100.0, delta=0.5, underlying_atr_pct=0.01,
    )
    assert stop_put == pytest.approx(stop_call)
    assert target_put == pytest.approx(target_call)


def test_greek_aware_stop_strictly_below_entry():
    """For any positive ATR + non-zero delta, stop < entry < target."""
    stop, target = compute_option_levels(
        entry=200.0, delta=0.3, underlying_atr_pct=0.02,
    )
    assert stop < 200.0
    assert target > 200.0


# --------------------------------------------------------------------------- #
# compute_option_levels — fallback paths
# --------------------------------------------------------------------------- #

def test_fallback_when_delta_is_none():
    """No delta → fall back to flat ratio (0.5 / 2.0)."""
    stop, target = compute_option_levels(
        entry=100.0, delta=None, underlying_atr_pct=0.01,
    )
    assert stop == pytest.approx(50.0)
    assert target == pytest.approx(200.0)


def test_fallback_when_delta_is_zero():
    """Zero delta (snapshot incomplete) → fall back to flat ratio."""
    stop, target = compute_option_levels(
        entry=100.0, delta=0.0, underlying_atr_pct=0.01,
    )
    assert stop == pytest.approx(50.0)
    assert target == pytest.approx(200.0)


def test_fallback_when_atr_is_none():
    """No ATR → fall back to flat ratio."""
    stop, target = compute_option_levels(
        entry=100.0, delta=0.5, underlying_atr_pct=None,
    )
    assert stop == pytest.approx(50.0)
    assert target == pytest.approx(200.0)


def test_fallback_when_atr_is_zero():
    """Zero ATR → fall back to flat ratio."""
    stop, target = compute_option_levels(
        entry=100.0, delta=0.5, underlying_atr_pct=0.0,
    )
    assert stop == pytest.approx(50.0)
    assert target == pytest.approx(200.0)


# --------------------------------------------------------------------------- #
# Invariants
# --------------------------------------------------------------------------- #

def test_levels_are_always_positive():
    """Even in pathological inputs, stop must remain > 0 (premiums can't be negative)."""
    # Pathological: delta=1, ATR=80% → naive stop would go negative
    stop, target = compute_option_levels(
        entry=100.0, delta=1.0, underlying_atr_pct=0.80,
    )
    assert stop > 0
    assert target > 100.0


def test_zero_entry_returns_zero_levels():
    """Degenerate input: entry=0 → both levels are 0 (no division)."""
    stop, target = compute_option_levels(
        entry=0.0, delta=0.5, underlying_atr_pct=0.01,
    )
    assert stop == 0.0
    assert target == 0.0
