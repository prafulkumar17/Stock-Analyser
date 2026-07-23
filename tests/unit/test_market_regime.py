"""Tests for the NIFTY market-regime filter."""
import pandas as pd

import src.analysis.market_regime as mr
from src.analysis.market_regime import market_regime_bullish


def test_default_closes_handles_yfinance_multiindex(monkeypatch):
    """yfinance now returns multi-index columns -> data['Close'] is a DataFrame,
    not a Series. The fetch must still extract a flat list of closes."""
    cols = pd.MultiIndex.from_tuples([("Close", "^NSEI"), ("Open", "^NSEI")])
    df = pd.DataFrame(
        [[100.0, 99.0], [101.0, 100.0], [102.0, 101.0]], columns=cols,
    )
    monkeypatch.setattr("yfinance.download", lambda *a, **k: df)
    assert mr._default_nifty_closes() == [100.0, 101.0, 102.0]


def test_default_closes_handles_flat_columns(monkeypatch):
    """Older single-index shape (data['Close'] is a Series) still works."""
    df = pd.DataFrame({"Close": [100.0, 101.0, 102.0], "Open": [99.0, 100.0, 101.0]})
    monkeypatch.setattr("yfinance.download", lambda *a, **k: df)
    assert mr._default_nifty_closes() == [100.0, 101.0, 102.0]


def test_default_closes_empty_when_no_data(monkeypatch):
    monkeypatch.setattr("yfinance.download", lambda *a, **k: pd.DataFrame())
    assert mr._default_nifty_closes() == []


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
