"""Tests for the price fetcher (Upstox-first, yfinance fallback, per-day cache)."""
from datetime import date
from unittest.mock import patch, MagicMock

import pandas as pd
import pytest

from src.notifier.price_fetcher import get_close_price, _CACHE, _normalize_ticker


def setup_function():
    """Clear the in-memory cache before each test."""
    _CACHE.clear()


def _stub_no_upstox(monkeypatch):
    """Force the equity & MCX resolvers to miss so yfinance is the path."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: None)


def _fake_history(price: float):
    """Build a yfinance-shaped DataFrame with one row."""
    return pd.DataFrame({"Close": [price]})


def test_get_close_price_returns_today_close(monkeypatch):
    _stub_no_upstox(monkeypatch)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("IGL.NS")
    assert price == 478.50


def test_get_close_price_caches_within_ttl_window(monkeypatch):
    """Back-to-back calls within the TTL share one fetch."""
    _stub_no_upstox(monkeypatch)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(478.50)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        get_close_price("IGL.NS")
        get_close_price("IGL.NS")
    assert mock_yf.call_count == 1


def test_get_close_price_refetches_after_ttl_expiry(monkeypatch):
    """After the TTL elapses, the cache must refetch — prevents stale prices
    being reused all day (the bug that caused INFY.NS to enter at the same
    morning LTP across 9 hours of intraday signal fires)."""
    _stub_no_upstox(monkeypatch)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(100.0)

    # Drive monotonic-style clock forward past the TTL between calls.
    clock = [1_000_000.0]
    monkeypatch.setattr("src.notifier.price_fetcher.time.time",
                        lambda: clock[0])
    monkeypatch.setattr("src.notifier.price_fetcher._CACHE_TTL_SEC", 30.0)

    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        get_close_price("IGL.NS")
        clock[0] += 5            # within TTL: cache hit
        get_close_price("IGL.NS")
        clock[0] += 60           # past TTL: refetch
        get_close_price("IGL.NS")

    assert mock_yf.call_count == 2


def test_get_close_price_returns_none_on_empty(monkeypatch):
    """Delisted/no-data tickers return None, not exception."""
    _stub_no_upstox(monkeypatch)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = pd.DataFrame()
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("DELISTED.NS")
    assert price is None


def test_get_close_price_returns_none_on_exception(monkeypatch):
    """Network failures return None, not exception (don't poison the MTM batch)."""
    _stub_no_upstox(monkeypatch)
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


def test_get_close_price_normalizes_before_fetch(monkeypatch):
    """get_close_price('INFY') must call yfinance with 'INFY.NS', not 'INFY'."""
    _stub_no_upstox(monkeypatch)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(1500.0)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        price = get_close_price("INFY")
    mock_yf.assert_called_once_with("INFY.NS")
    assert price == 1500.0


# --- Upstox-first path -------------------------------------------------------


def test_uses_upstox_for_equity_when_resolved(monkeypatch):
    """Equity ticker that resolves to an Upstox key uses Upstox spot, not yfinance."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018" if t == "RELIANCE.NS" else None)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: 1412.75)
    with patch("src.notifier.price_fetcher.yf.Ticker") as mock_yf:
        price = get_close_price("RELIANCE.NS")
    assert price == 1412.75
    mock_yf.assert_not_called()


def test_uses_upstox_for_mcx_when_resolved(monkeypatch):
    """MCX ticker that resolves to an Upstox FUT key uses Upstox spot, not yfinance."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: "MCX_FO|459277" if t == "MCX_GOLD" else None)
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: 73250.0)
    with patch("src.notifier.price_fetcher.yf.Ticker") as mock_yf:
        price = get_close_price("MCX_GOLD")
    assert price == 73250.0
    mock_yf.assert_not_called()


def test_falls_back_to_yfinance_when_upstox_returns_none(monkeypatch):
    """Upstox key resolves but spot endpoint returns None → fall through to yfinance."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: "NSE_EQ|FAKE")
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: None)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(99.99)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        price = get_close_price("RELIANCE.NS")
    assert price == 99.99
    mock_yf.assert_called_once_with("RELIANCE.NS")


def test_normalize_ticker_hpcl_aliased_to_hindpetro():
    """HPCL is the company's common name; the listed NSE/BSE symbol is
    HINDPETRO. Without this alias every HPCL signal drops at the price-fetch
    boundary because Upstox / yfinance only carry the canonical symbol."""
    assert _normalize_ticker("HPCL.NS") == "HINDPETRO.NS"
    assert _normalize_ticker("HPCL.BO") == "HINDPETRO.BO"
    assert _normalize_ticker("HPCL") == "HINDPETRO.NS"


def test_zero_upstox_ltp_falls_through_to_yfinance(monkeypatch):
    """Upstox returns last_price=0.0 on no-trade-today contracts. Must be
    treated as missing so the fallback runs instead of caching a useless 0
    that fails downstream `price > 0` checks."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: "NSE_EQ|FAKE")
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: 0.0)
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(123.45)
    with patch("src.notifier.price_fetcher.yf.Ticker",
               return_value=fake_ticker) as mock_yf:
        price = get_close_price("ILLIQUID.NS")
    assert price == 123.45
    mock_yf.assert_called_once_with("ILLIQUID.NS")


def test_mcx_zero_ltp_uses_historical_settlement(monkeypatch):
    """MCX_COTTON had no trades today → Upstox spot returns 0.0. Fall back to
    most-recent settlement close from get_historical_candles (yfinance has
    no MCX coverage)."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: "MCX_FO|510483")
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: 0.0)
    monkeypatch.setattr(
        "src.notifier.price_fetcher.get_historical_candles",
        lambda key: pd.DataFrame({
            "open": [55000.0, 55500.0],
            "high": [55800.0, 55900.0],
            "low": [54900.0, 55400.0],
            "close": [55700.0, 55850.0],
            "volume": [120, 90],
            "oi": [12000, 12100],
        }),
    )
    with patch("src.notifier.price_fetcher.yf.Ticker") as mock_yf:
        price = get_close_price("MCX_COTTON")
    assert price == 55850.0
    mock_yf.assert_not_called()


def test_mcx_zero_ltp_and_no_history_returns_none(monkeypatch):
    """If LTP is 0 and historical candles are empty, fall through to yfinance
    which has no MCX coverage and returns empty → None. Don't crash, don't
    cache a 0."""
    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key",
                        lambda t: None)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key",
                        lambda t: "MCX_FO|510483")
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: 0.0)
    monkeypatch.setattr(
        "src.notifier.price_fetcher.get_historical_candles",
        lambda key: pd.DataFrame(),
    )
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = pd.DataFrame()
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("MCX_COTTON")
    assert price is None


def test_unmapped_pattern_skips_upstox_and_uses_yfinance(monkeypatch):
    """Index symbol like ^NSEI shouldn't even try Upstox — straight to yfinance."""
    eq_calls = {"n": 0}
    mcx_calls = {"n": 0}

    def eq(t):
        eq_calls["n"] += 1
        return None
    def mcx(t):
        mcx_calls["n"] += 1
        return None

    monkeypatch.setattr("src.notifier.price_fetcher.equity_instrument_key", eq)
    monkeypatch.setattr("src.notifier.price_fetcher.mcx_instrument_key", mcx)
    monkeypatch.setattr("src.notifier.price_fetcher.upstox_get_spot",
                        lambda key: pytest.fail("upstox should NOT be called for ^NSEI"))
    fake_ticker = MagicMock()
    fake_ticker.history.return_value = _fake_history(22500.0)
    with patch("src.notifier.price_fetcher.yf.Ticker", return_value=fake_ticker):
        price = get_close_price("^NSEI")
    assert price == 22500.0
    # Neither resolver was called for an index symbol
    assert eq_calls["n"] == 0
    assert mcx_calls["n"] == 0
