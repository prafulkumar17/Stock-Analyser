"""Tests for option_instrument_key — resolve a contract to its Upstox key."""
from datetime import date
from unittest.mock import patch

from src.options import chain_fetcher


_FAKE_CHAIN = {
    "data": [
        {
            "strike_price": 25000,
            "call_options": {"instrument_key": "NSE_FO|54321"},
            "put_options":  {"instrument_key": "NSE_FO|54322"},
        },
        {
            "strike_price": 25100,
            "call_options": {"instrument_key": "NSE_FO|54323"},
            "put_options":  {"instrument_key": "NSE_FO|54324"},
        },
    ]
}


def setup_function(_):
    chain_fetcher._SPOT_CACHE.clear()
    chain_fetcher._EXPIRY_CACHE.clear()
    chain_fetcher._CHAIN_CACHE.clear()


def test_option_instrument_key_returns_call_key():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 25000, expiry, "CE")
        assert key == "NSE_FO|54321"


def test_option_instrument_key_returns_put_key():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 25100, expiry, "PE")
        assert key == "NSE_FO|54324"


def test_option_instrument_key_unknown_strike_returns_none():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 99999, expiry, "CE")
        assert key is None


def test_option_instrument_key_unknown_underlying_returns_none():
    expiry = date(2026, 5, 28)
    key = chain_fetcher.option_instrument_key("UNKNOWN", 25000, expiry, "CE")
    assert key is None


def test_option_instrument_key_returns_none_when_chain_fetch_fails():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry", return_value=None):
        key = chain_fetcher.option_instrument_key("NIFTY", 25000, expiry, "CE")
        assert key is None
