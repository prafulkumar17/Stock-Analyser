"""Tests for the price fetcher (yfinance wrapper with per-day cache)."""
from datetime import date
from unittest.mock import patch, MagicMock

import pandas as pd

from src.notifier.price_fetcher import get_close_price, _CACHE, _normalize_ticker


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


# --- _normalize_ticker -------------------------------------------------------

def test_normalize_ticker_bare_equity_gets_ns_suffix():
    """Bare 'INFY' was hitting the NYSE ADR — must rewrite to '.NS'."""
    assert _normalize_ticker("INFY") == "INFY.NS"
    assert _normalize_ticker("RELIANCE") == "RELIANCE.NS"


def test_normalize_ticker_already_suffixed_passes_through():
    assert _normalize_ticker("INFY.NS") == "INFY.NS"
    assert _normalize_ticker("TATASTEEL.BO") == "TATASTEEL.BO"


def test_normalize_ticker_mcx_passes_through():
    assert _normalize_ticker("MCX_CRUDE") == "MCX_CRUDE"
    assert _normalize_ticker("MCX_GOLD") == "MCX_GOLD"


def test_normalize_ticker_option_symbol_passes_through():
    assert (_normalize_ticker("BANKNIFTY-52000-PE-2026-05-28")
            == "BANKNIFTY-52000-PE-2026-05-28")


def test_normalize_ticker_index_caret_passes_through():
    assert _normalize_ticker("^NSEI") == "^NSEI"


def test_get_close_price_normalizes_before_fetch():
    """get_close_price('INFY') must call yfinance with 'INFY.NS', not 'INFY'."""
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(1500.0)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        price = get_close_price("INFY")
    mock_yf.assert_called_once_with("INFY.NS")
    assert price == 1500.0
