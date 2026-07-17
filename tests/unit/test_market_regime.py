"""Tests for the NIFTY market-regime filter."""
from src.analysis.market_regime import market_regime_bullish


def test_bullish_when_last_close_above_ma():
    # last close (110) is above the 5-day MA of the last 5 -> uptrend
    closes = [100, 102, 104, 106, 108, 110]
    assert market_regime_bullish(fetch_closes=lambda: closes, ma_days=5) is True


def test_bearish_when_last_close_below_ma():
    # rising then a sharp drop: last (90) below the 5-day MA -> downtrend
    closes = [100, 102, 104, 106, 108, 90]
    assert market_regime_bullish(fetch_closes=lambda: closes, ma_days=5) is False


def test_none_when_insufficient_history():
    assert market_regime_bullish(fetch_closes=lambda: [100, 101], ma_days=50) is None


def test_none_when_fetch_empty():
    assert market_regime_bullish(fetch_closes=lambda: [], ma_days=5) is None


def test_at_the_ma_counts_as_bullish():
    # last close exactly equals the MA -> not a downtrend
    closes = [100, 100, 100, 100, 100]
    assert market_regime_bullish(fetch_closes=lambda: closes, ma_days=5) is True
