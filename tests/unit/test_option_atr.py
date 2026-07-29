"""Realised daily ATR% for option underlyings, measured from Upstox candles."""
from datetime import date, timedelta

import pandas as pd
import pytest

import src.options.atr as atrmod
from src.options.atr import atr_pct_for_underlying, realised_atr_pct


def _candles(n=90, close=24000.0, daily_range=240.0):
    """Synthetic daily OHLC with a constant true range of `daily_range`."""
    idx = pd.date_range(end=date.today(), periods=n, freq="D", tz="Asia/Kolkata")
    return pd.DataFrame({
        "open":   [close] * n,
        "high":   [close + daily_range / 2] * n,
        "low":    [close - daily_range / 2] * n,
        "close":  [close] * n,
        "volume": [1_000_000] * n,
        "oi":     [0] * n,
    }, index=idx)


@pytest.fixture(autouse=True)
def _clear_cache():
    atrmod._ATR_CACHE.clear()
    atrmod._FAILURE_UNTIL.clear()
    yield
    atrmod._ATR_CACHE.clear()
    atrmod._FAILURE_UNTIL.clear()


def test_realised_atr_pct_is_atr_over_spot(monkeypatch):
    """A constant 240-point range on a 24000 close is a 1.0% daily ATR."""
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: _candles(close=24000.0, daily_range=240.0))
    assert realised_atr_pct("NIFTY") == pytest.approx(0.01, rel=1e-3)


def test_realised_atr_pct_tracks_actual_volatility(monkeypatch):
    """Double the daily range -> double the ATR%. This is the whole point:
    the band must widen when the index actually gets more volatile."""
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: _candles(close=24000.0, daily_range=480.0))
    assert realised_atr_pct("NIFTY") == pytest.approx(0.02, rel=1e-3)


def test_realised_atr_pct_none_when_no_candles(monkeypatch):
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: pd.DataFrame())
    assert realised_atr_pct("NIFTY") is None


def test_realised_atr_pct_none_for_unmapped_underlying(monkeypatch):
    """MCX_SILVER has a default ATR but no Upstox instrument key."""
    called = []
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: called.append(1) or _candles())
    assert realised_atr_pct("MCX_SILVER") is None
    assert called == []  # never even attempted the fetch


def test_realised_atr_pct_none_when_too_few_candles(monkeypatch):
    """compute_technical_indicators needs >=50 rows; short history must not
    produce a bogus number."""
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: _candles(n=20))
    assert realised_atr_pct("NIFTY") is None


def test_realised_atr_pct_is_cached_per_day(monkeypatch):
    """Daily ATR doesn't move intraday — one fetch per underlying per day."""
    calls = []
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: calls.append(1) or _candles())
    realised_atr_pct("NIFTY")
    realised_atr_pct("NIFTY")
    realised_atr_pct("NIFTY")
    assert len(calls) == 1


def test_failures_back_off_instead_of_refetching_per_leg(monkeypatch):
    """An expired token makes the candles call block for its full timeout.
    Emitters price several legs a minute, so a failure must not be retried on
    every one of them."""
    calls = []

    def always_fails(*a, **k):
        calls.append(1)
        return pd.DataFrame()

    monkeypatch.setattr(atrmod, "get_historical_candles", always_fails)
    for _ in range(5):
        assert realised_atr_pct("NIFTY") is None
    assert len(calls) == 1


def test_back_off_expires_so_a_refreshed_token_is_picked_up(monkeypatch):
    """The back-off is short — once it lapses we try again rather than
    running on the fallback for the rest of the session."""
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        return pd.DataFrame() if len(calls) == 1 else _candles()

    monkeypatch.setattr(atrmod, "get_historical_candles", flaky)
    assert realised_atr_pct("NIFTY") is None

    atrmod._FAILURE_UNTIL.clear()  # simulate the back-off window elapsing
    assert realised_atr_pct("NIFTY") == pytest.approx(0.01, rel=1e-3)


def test_atr_pct_for_underlying_prefers_measured_value(monkeypatch):
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: _candles(close=24000.0, daily_range=480.0))
    # Hardcoded NIFTY default is 0.010; measured is 0.020.
    assert atr_pct_for_underlying("NIFTY") == pytest.approx(0.02, rel=1e-3)


def test_atr_pct_for_underlying_falls_back_to_default(monkeypatch):
    """Token expired / API down -> use the educated default, never crash."""
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: pd.DataFrame())
    assert atr_pct_for_underlying("NIFTY") == pytest.approx(0.010)
    assert atr_pct_for_underlying("MCX_GOLDM") == pytest.approx(0.008)
    assert atr_pct_for_underlying("XYZ_UNKNOWN") == pytest.approx(0.015)


def test_atr_pct_for_underlying_survives_an_exception(monkeypatch):
    """Never let a market-data problem stop a trade being priced."""
    def boom(*a, **k):
        raise RuntimeError("upstox down")

    monkeypatch.setattr(atrmod, "get_historical_candles", boom)
    assert atr_pct_for_underlying("NIFTY") == pytest.approx(0.010)


def test_implausible_atr_is_rejected(monkeypatch):
    """A 50%/day ATR means the candles are garbage, not that NIFTY moved 50%."""
    monkeypatch.setattr(atrmod, "get_historical_candles",
                        lambda *a, **k: _candles(close=24000.0, daily_range=24000.0))
    assert realised_atr_pct("NIFTY") is None
