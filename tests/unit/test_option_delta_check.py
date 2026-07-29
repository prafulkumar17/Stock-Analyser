"""Black-Scholes cross-check on the delta Upstox reports for a leg."""
from datetime import date, timedelta

import pytest

import src.options.levels as levels
from src.options.chain_fetcher import OptionSnapshot
from src.options.levels import black_scholes_delta, validate_option_leg


def _snap(premium, delta, spot=24000.0, iv=11.47):
    return OptionSnapshot(
        premium=premium, underlying_spot=spot, iv=iv, delta=delta,
        gamma=None, theta=None, vega=None, oi=None, volume=None,
        bid=None, ask=None,
    )


# --------------------------------------------------------------------------- #
# black_scholes_delta
# --------------------------------------------------------------------------- #

def test_atm_call_delta_is_just_above_half():
    """At the money with a little carry, N(d1) sits slightly above 0.5."""
    d = black_scholes_delta(spot=24000.0, strike=24000.0, option_type="CE",
                            iv_pct=11.47, dte_days=6)
    assert 0.50 < d < 0.58


def test_deep_itm_call_delta_approaches_one():
    d = black_scholes_delta(spot=24176.0, strike=23350.0, option_type="CE",
                            iv_pct=11.47, dte_days=6)
    assert d > 0.95


def test_deep_otm_call_delta_approaches_zero():
    d = black_scholes_delta(spot=24000.0, strike=25500.0, option_type="CE",
                            iv_pct=11.47, dte_days=6)
    assert d < 0.05


def test_put_delta_is_call_delta_minus_one():
    """Put-call parity on delta."""
    c = black_scholes_delta(spot=24000.0, strike=24100.0, option_type="CE",
                            iv_pct=12.0, dte_days=10)
    p = black_scholes_delta(spot=24000.0, strike=24100.0, option_type="PE",
                            iv_pct=12.0, dte_days=10)
    assert p == pytest.approx(c - 1.0, abs=1e-9)


def test_delta_is_none_without_usable_inputs():
    assert black_scholes_delta(24000.0, 24000.0, "CE", iv_pct=0.0, dte_days=6) is None
    assert black_scholes_delta(24000.0, 24000.0, "CE", iv_pct=12.0, dte_days=0) is None
    assert black_scholes_delta(0.0, 24000.0, "CE", iv_pct=12.0, dte_days=6) is None


def test_matches_a_real_upstox_delta():
    """Real capture: NIFTY 24000 CE, spot 24020.35, iv 11.2, 6 DTE ->
    Upstox reported delta 0.5561. Our recompute must land close."""
    d = black_scholes_delta(spot=24020.35, strike=24000.0, option_type="CE",
                            iv_pct=11.2, dte_days=6)
    assert d == pytest.approx(0.5561, abs=0.08)


# --------------------------------------------------------------------------- #
# validate_option_leg — delta cross-check
# --------------------------------------------------------------------------- #

def test_leg_with_grossly_wrong_delta_is_rejected(monkeypatch):
    """A deep-ITM call must have delta near 1. A reported 0.15 means the feed
    is wrong about this leg, so don't price a trade off it."""
    monkeypatch.setattr(levels, "DELTA_TOLERANCE", 0.25)
    snap = _snap(900.0, delta=0.15, spot=24176.0)
    reason = validate_option_leg(
        snap, strike=23350.0, option_type="CE",
        expiry=date.today() + timedelta(days=6), today=date.today(),
    )
    assert reason is not None
    assert "delta" in reason.lower()


def test_leg_with_consistent_delta_passes(monkeypatch):
    monkeypatch.setattr(levels, "DELTA_TOLERANCE", 0.25)
    snap = _snap(150.0, delta=0.53, spot=24000.0)
    assert validate_option_leg(
        snap, strike=24000.0, option_type="CE",
        expiry=date.today() + timedelta(days=6), today=date.today(),
    ) is None


def test_check_is_skipped_when_expiry_not_supplied(monkeypatch):
    """Callers that don't pass expiry keep the old behaviour."""
    monkeypatch.setattr(levels, "DELTA_TOLERANCE", 0.25)
    snap = _snap(900.0, delta=0.15, spot=24176.0)
    assert validate_option_leg(snap, strike=23350.0, option_type="CE") is None


def test_check_is_skipped_when_iv_missing(monkeypatch):
    """No IV -> no recompute possible. Don't reject on a guess."""
    monkeypatch.setattr(levels, "DELTA_TOLERANCE", 0.25)
    snap = _snap(900.0, delta=0.15, spot=24176.0, iv=None)
    assert validate_option_leg(
        snap, strike=23350.0, option_type="CE",
        expiry=date.today() + timedelta(days=6), today=date.today(),
    ) is None


def test_zero_tolerance_disables_the_check(monkeypatch):
    monkeypatch.setattr(levels, "DELTA_TOLERANCE", 0.0)
    snap = _snap(900.0, delta=0.15, spot=24176.0)
    assert validate_option_leg(
        snap, strike=23350.0, option_type="CE",
        expiry=date.today() + timedelta(days=6), today=date.today(),
    ) is None
