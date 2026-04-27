"""Tests for the NSE option chain client."""
from datetime import date

import respx
import httpx
import pytest

from src.options.chain_fetcher import (
    get_chain, get_underlying_spot, get_available_expiries, get_option_premium,
    _CACHE,
)


def setup_function():
    _CACHE.clear()


def _fake_chain_response(spot=23042.50, expiries=None, strikes=None):
    """Build an NSE-shaped chain response."""
    expiries = expiries or ["2026-05-08", "2026-05-15", "2026-05-29"]
    strikes = strikes or [
        {"strike": 23000, "expiry": "2026-05-08", "ce_last": 145.30, "pe_last": 102.50},
        {"strike": 23000, "expiry": "2026-05-15", "ce_last": 200.10, "pe_last": 150.40},
        {"strike": 22950, "expiry": "2026-05-08", "ce_last": 165.50, "pe_last": 90.20},
    ]
    return {
        "records": {
            "underlyingValue": spot,
            "expiryDates": expiries,
            "data": [
                {
                    "strikePrice": s["strike"],
                    "expiryDate": s["expiry"],
                    "CE": {"lastPrice": s["ce_last"], "openInterest": 12500},
                    "PE": {"lastPrice": s["pe_last"], "openInterest": 9800},
                }
                for s in strikes
            ],
        }
    }


def test_get_chain_returns_data():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        chain = get_chain("NIFTY")
    assert chain is not None
    assert chain["records"]["underlyingValue"] == 23042.50


def test_get_chain_caches_within_same_day():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        route = mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        get_chain("NIFTY")
        get_chain("NIFTY")
    assert route.call_count == 1


def test_get_chain_returns_none_on_401():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        chain = get_chain("NIFTY")
    assert chain is None


def test_get_chain_returns_none_on_network_error():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            side_effect=httpx.ConnectError("boom")
        )
        chain = get_chain("NIFTY")
    assert chain is None


def test_get_underlying_spot():
    fixture = _fake_chain_response(spot=23100.75)
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot == 23100.75


def test_get_underlying_spot_returns_none_on_failure():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot is None


def test_get_available_expiries_returns_sorted_dates():
    fixture = _fake_chain_response(expiries=["2026-05-29", "2026-05-08", "2026-05-15"])
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == [
        date(2026, 5, 8), date(2026, 5, 15), date(2026, 5, 29),
    ]


def test_get_available_expiries_returns_empty_on_failure():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == []


def test_get_option_premium_returns_lastprice():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        premium = get_option_premium("NIFTY", 23000.0, date(2026, 5, 8), "CE")
    assert premium == 145.30


def test_get_option_premium_returns_none_for_missing_strike():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        # 23500 not in fixture
        premium = get_option_premium("NIFTY", 23500.0, date(2026, 5, 8), "CE")
    assert premium is None


def test_get_option_premium_returns_none_for_missing_expiry():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        # 2026-06-15 not in fixture
        premium = get_option_premium("NIFTY", 23000.0, date(2026, 6, 15), "CE")
    assert premium is None


def test_get_chain_does_not_cache_failures():
    """A 401 must NOT poison the cache — next call retries."""
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        route = mock.get("/api/option-chain-indices").mock(
            side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=_fake_chain_response()),
            ]
        )
        first = get_chain("NIFTY")
        second = get_chain("NIFTY")
    assert first is None
    assert second is not None      # cache wasn't poisoned
    assert route.call_count == 2   # both attempts hit network


def test_get_option_premium_returns_none_when_lastprice_missing():
    """CE/PE leg present but no 'lastPrice' key → None (not 0.0)."""
    fixture = {
        "records": {
            "underlyingValue": 23000.0,
            "expiryDates": ["2026-05-08"],
            "data": [
                {
                    "strikePrice": 23000,
                    "expiryDate": "2026-05-08",
                    "CE": {"openInterest": 0},  # no lastPrice
                    "PE": {"lastPrice": 100.0},
                }
            ],
        }
    }
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        premium = get_option_premium("NIFTY", 23000.0, date(2026, 5, 8), "CE")
    assert premium is None
