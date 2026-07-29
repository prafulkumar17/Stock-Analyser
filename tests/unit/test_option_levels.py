"""Tests for src/options/levels.py — delta-leverage option stop/target formula
plus the pre-trade leg validation that keeps untradeable strikes out of the book.
"""
import pytest

from src.options.chain_fetcher import OptionSnapshot
from src.options.levels import (
    compute_option_levels,
    default_atr_pct_for_underlying,
    intrinsic_value,
    validate_option_leg,
)


def _snap(premium, *, delta=0.5, spot=24176.65):
    """Minimal OptionSnapshot; only premium/delta/spot matter to these tests."""
    return OptionSnapshot(
        premium=premium, underlying_spot=spot, iv=12.0, delta=delta,
        gamma=None, theta=None, vega=None, oi=None, volume=None,
        bid=None, ask=None,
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
# compute_option_levels — the delta-leverage formula
# --------------------------------------------------------------------------- #

def test_levels_scale_with_spot_over_premium_leverage():
    """Delta maps underlying POINTS to premium POINTS — the band must be
    expressed relative to premium, i.e. multiplied by spot/entry.

    entry 200, delta 0.5, spot 20000, ATR 1%:
        underlying daily move = 200 pts
        premium daily move    = 0.5 * 200 = 100 pts = 50% of the 200 premium
        stop   = 200 * (1 - 0.5 * 0.50) = 150
        target = 200 * (1 + 1.0 * 0.50) = 300
    """
    levels = compute_option_levels(
        entry=200.0, delta=0.5, underlying_atr_pct=0.01, underlying_spot=20000.0,
    )
    assert levels is not None
    stop, target = levels
    assert stop == pytest.approx(150.0)
    assert target == pytest.approx(300.0)


def test_cheap_otm_option_gets_a_wider_band_than_expensive_itm_option():
    """Same underlying move is a far bigger % of a small premium. A 10-rupee
    leg must not get the same band as a 700-rupee leg."""
    cheap = compute_option_levels(
        entry=10.0, delta=0.05, underlying_atr_pct=0.01, underlying_spot=24000.0,
    )
    rich = compute_option_levels(
        entry=700.0, delta=0.90, underlying_atr_pct=0.01, underlying_spot=24000.0,
    )
    cheap_stop_pct = 1.0 - cheap[0] / 10.0
    rich_stop_pct = 1.0 - rich[0] / 700.0
    assert cheap_stop_pct > rich_stop_pct


def test_reward_is_twice_the_risk():
    """0.5x / 1.0x multipliers give a 1:2 risk-reward at any moneyness."""
    entry = 176.65
    stop, target = compute_option_levels(
        entry=entry, delta=0.556, underlying_atr_pct=0.01, underlying_spot=24000.0,
    )
    assert (target - entry) == pytest.approx(2.0 * (entry - stop))


def test_negative_delta_put_uses_absolute_value():
    """Put delta is negative; the band must be identical to the mirrored call."""
    put = compute_option_levels(
        entry=200.0, delta=-0.5, underlying_atr_pct=0.01, underlying_spot=20000.0,
    )
    call = compute_option_levels(
        entry=200.0, delta=0.5, underlying_atr_pct=0.01, underlying_spot=20000.0,
    )
    assert put == pytest.approx(call)


def test_stop_is_floored_so_premium_never_goes_negative():
    """Pathological leverage would drive the raw stop below zero."""
    stop, target = compute_option_levels(
        entry=100.0, delta=1.0, underlying_atr_pct=0.80, underlying_spot=100000.0,
    )
    assert stop == pytest.approx(10.0)  # entry * _MIN_STOP_RATIO
    assert target > 100.0


def test_typical_atm_nifty_weekly_band_is_not_noise_width():
    """Regression guard for the pre-fix bug: an ATM NIFTY weekly used to get a
    0.8% stop, which stopped out on bid-ask noise. It must now be tens of %."""
    entry = 176.65
    stop, _ = compute_option_levels(
        entry=entry, delta=0.556, underlying_atr_pct=0.01, underlying_spot=24000.0,
    )
    assert 0.20 < (1.0 - stop / entry) < 0.60


# --------------------------------------------------------------------------- #
# compute_option_levels — unusable inputs are rejected, never guessed
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("kwargs", [
    pytest.param(dict(delta=None), id="delta_none"),
    pytest.param(dict(delta=0.0), id="delta_zero"),
    pytest.param(dict(underlying_atr_pct=None), id="atr_none"),
    pytest.param(dict(underlying_atr_pct=0.0), id="atr_zero"),
    pytest.param(dict(underlying_spot=None), id="spot_none"),
    pytest.param(dict(underlying_spot=0.0), id="spot_zero"),
    pytest.param(dict(entry=0.0), id="entry_zero"),
])
def test_unusable_inputs_return_none_instead_of_a_flat_guess(kwargs):
    """A missing Greek means an untradeable strike. Returning a flat 0.5/2.0
    band silently booked 50%-stop trades — the caller must reject instead."""
    base = dict(entry=200.0, delta=0.5, underlying_atr_pct=0.01,
                underlying_spot=20000.0)
    base.update(kwargs)
    assert compute_option_levels(**base) is None


# --------------------------------------------------------------------------- #
# intrinsic_value
# --------------------------------------------------------------------------- #

def test_intrinsic_value_call_in_the_money():
    assert intrinsic_value(23350.0, "CE", 24176.65) == pytest.approx(826.65)


def test_intrinsic_value_call_out_of_the_money_is_zero():
    assert intrinsic_value(24500.0, "CE", 24176.65) == 0.0


def test_intrinsic_value_put_in_the_money():
    assert intrinsic_value(24500.0, "PE", 24176.65) == pytest.approx(323.35)


def test_intrinsic_value_put_out_of_the_money_is_zero():
    assert intrinsic_value(23350.0, "PE", 24176.65) == 0.0


# --------------------------------------------------------------------------- #
# validate_option_leg
# --------------------------------------------------------------------------- #

def test_valid_atm_leg_passes():
    snap = _snap(150.0, delta=0.5, spot=24176.65)
    assert validate_option_leg(
        snap, strike=24200.0, option_type="CE",
        reference_spot=24176.65, strike_interval=50,
    ) is None


def test_leg_with_zero_delta_is_rejected():
    """Upstox zeroes Greeks on illiquid strikes — that is a no-trade signal."""
    snap = _snap(150.0, delta=0.0)
    reason = validate_option_leg(snap, strike=24200.0, option_type="CE")
    assert reason is not None
    assert "delta" in reason.lower()


def test_leg_priced_below_intrinsic_is_rejected():
    """The real 2026-07-29 trade: 23350 CE at 711.35 with spot 24176.65,
    intrinsic 826.65. A premium below intrinsic is a stale quote."""
    snap = _snap(711.35, delta=0.9, spot=24176.65)
    reason = validate_option_leg(snap, strike=23350.0, option_type="CE")
    assert reason is not None
    assert "intrinsic" in reason.lower()


def test_leg_is_rejected_when_chain_spot_disagrees_with_reference_spot():
    """Strike was picked off the LTP endpoint (23350) while the chain says
    24176.65 — more than one strike interval apart, so the strike is wrong.

    Premium 900 is above the 826.65 intrinsic so the stale-quote check passes
    and this test isolates the spot-disagreement condition."""
    snap = _snap(900.0, delta=0.9, spot=24176.65)
    reason = validate_option_leg(
        snap, strike=23350.0, option_type="CE",
        reference_spot=23350.0, strike_interval=50,
    )
    assert reason is not None
    assert "spot" in reason.lower()


def test_small_spot_disagreement_within_one_strike_interval_is_allowed():
    """Spot ticks between the LTP call and the chain call — that is normal."""
    snap = _snap(150.0, delta=0.5, spot=24176.65)
    assert validate_option_leg(
        snap, strike=24200.0, option_type="CE",
        reference_spot=24150.0, strike_interval=50,
    ) is None


def test_missing_snapshot_is_rejected():
    assert validate_option_leg(None, strike=24200.0, option_type="CE") is not None


def test_non_positive_premium_is_rejected():
    snap = _snap(0.0, delta=0.5)
    reason = validate_option_leg(snap, strike=24200.0, option_type="CE")
    assert reason is not None
    assert "premium" in reason.lower()


def test_missing_chain_spot_is_rejected():
    snap = _snap(150.0, delta=0.5, spot=None)
    reason = validate_option_leg(snap, strike=24200.0, option_type="CE")
    assert reason is not None
    assert "spot" in reason.lower()
