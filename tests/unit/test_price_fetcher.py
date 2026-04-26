"""Tests for the price fetcher (yfinance wrapper with per-day cache)."""
from datetime import date
from unittest.mock import patch, MagicMock

import pandas as pd

from src.notifier.price_fetcher import get_close_price, _CACHE


def setup_function():
    """Clear the in-memory cache before each test."""
    _CACHE.clear()


def _fake_history(price: float):
    """Build a yfinance-shaped DataFrame with one row."""
    return pd.DataFrame({"Close": [price]})


def test_get_close_price_returns_today_close():
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("IGL.NS")
    assert price == 478.50


def test_get_close_price_caches_within_same_day():
    """Second call on same day should NOT hit yfinance again."""
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        get_close_price("IGL.NS")
        get_close_price("IGL.NS")
    assert mock_yf.call_count == 1


def test_get_close_price_returns_none_on_empty():
    """Delisted/no-data tickers return None, not exception."""
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = pd.DataFrame()
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("DELISTED.NS")
    assert price is None


def test_get_close_price_returns_none_on_exception():
    """Network failures return None, not exception (don't poison the MTM batch)."""
    with patch("src.notifier.price_fetcher.yf.Ticker",
               side_effect=RuntimeError("network down")):
        price = get_close_price("IGL.NS")
    assert price is None
