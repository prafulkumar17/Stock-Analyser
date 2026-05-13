"""Tests for the option chain facade. Mocks Upstox under the hood."""
from datetime import date

import httpx
import pytest
import respx

from src.options.chain_fetcher import (
    get_underlying_spot, get_available_expiries, get_option_premium,
    get_option_snapshot, OptionSnapshot,
    _SPOT_CACHE, _EXPIRY_CACHE, _CHAIN_CACHE,
)


@pytest.fixture(autouse=True)
def _reset_caches_and_token(monkeypatch):
    _SPOT_CACHE.clear()
    _EXPIRY_CACHE.clear()
    _CHAIN_CACHE.clear()
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("UPSTOX_BASE_URL", "https://api.upstox.com")


def _spot_response(price=24500.0):
    return {
        "status": "success",
        "data": {"NSE_INDEX:Nifty 50": {"last_price": price}},
    }


def _contract_response(expiries):
    return {
        "status": "success",
        "data": [
            {"expiry": e, "strike_price": 24500, "instrument_type": "CE"}
            for e in expiries
        ],
    }


def _chain_response(expiry, strikes):
    return {
        "status": "success",
        "data": [
            {
                "expiry": expiry,
                "strike_price": s["strike"],
                "underlying_spot_price": 24500.0,
                "call_options": {"market_data": {"ltp": s["ce_ltp"]}},
                "put_options":  {"market_data": {"ltp": s["pe_ltp"]}},
            }
            for s in strikes
        ],
    }


# --- get_underlying_spot ---

def test_get_underlying_spot_via_upstox():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=_spot_response(price=24523.75))
        )
        spot = get_underlying_spot("NIFTY")
    assert spot == 24523.75


def test_get_underlying_spot_caches_within_same_day():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=_spot_response())
        )
        get_underlying_spot("NIFTY")
        get_underlying_spot("NIFTY")
    assert route.call_count == 1


def test_get_underlying_spot_caches_success_only():
    """A failure must not poison the cache — next call retries."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/market-quote/ltp").mock(
            side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=_spot_response(price=24600.0)),
            ]
        )
        first = get_underlying_spot("NIFTY")
        second = get_underlying_spot("NIFTY")
    assert first is None
    assert second == 24600.0
    assert route.call_count == 2


def test_get_underlying_spot_returns_none_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(401)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot is None


# --- get_available_expiries ---

def test_get_available_expiries_returns_sorted():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=_contract_response(
                ["2026-05-29", "2026-04-30", "2026-05-08"],
            ))
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == [
        date(2026, 4, 30), date(2026, 5, 8), date(2026, 5, 29),
    ]


def test_get_available_expiries_caches_within_same_day():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=_contract_response(["2026-04-30"]))
        )
        get_available_expiries("NIFTY")
        get_available_expiries("NIFTY")
    assert route.call_count == 1


def test_get_available_expiries_returns_empty_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(503)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == []


# --- get_option_premium ---

def test_get_option_premium_returns_ltp():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium == 50.0


def test_get_option_premium_returns_pe_ltp():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "PE")
    assert premium == 60.0


def test_get_option_premium_returns_none_for_missing_strike():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 25000.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_returns_none_when_ltp_missing():
    """CE leg present but no 'ltp' key → None (not 0.0)."""
    fixture = {
        "status": "success",
        "data": [
            {
                "expiry": "2026-04-30",
                "strike_price": 24500.0,
                "underlying_spot_price": 24500.0,
                "call_options": {"market_data": {}},  # no ltp
                "put_options":  {"market_data": {"ltp": 60.0}},
            }
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_returns_none_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(401)
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_caches_per_expiry():
    """Two calls for the same (underlying, expiry) hit Upstox once."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
        get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "PE")
    assert route.call_count == 1


def test_get_option_premium_does_not_cache_failures():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/chain").mock(
            side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=_chain_response(
                    "2026-04-30",
                    [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
                )),
            ]
        )
        first = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
        second = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert first is None
    assert second == 50.0
    assert route.call_count == 2


def test_unknown_underlying_returns_none():
    """Symbols not in _INSTRUMENT_KEY map should return None / [] without HTTP."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        # No mock route set → any HTTP call would raise
        spot = get_underlying_spot("UNKNOWN")
        expiries = get_available_expiries("UNKNOWN")
        premium = get_option_premium("UNKNOWN", 100, date(2026, 4, 30), "CE")
    assert spot is None
    assert expiries == []
    assert premium is None


def test_get_underlying_spot_mcx_goldm():
    fixture = {
        "status": "success",
        "data": {"MCX_FO:Goldm": {"last_price": 65043.0}},
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("MCX_GOLDM")
    assert spot == 65043.0


def test_get_underlying_spot_mcx_crudeoilm():
    fixture = {
        "status": "success",
        "data": {"MCX_FO:Crudeoilm": {"last_price": 6543.0}},
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("MCX_CRUDEOILM")
    assert spot == 6543.0


# --- get_option_snapshot (Greeks/IV/OI capture) ---

def _full_chain_response(expiry, strike, ce_ltp, pe_ltp, *,
                         underlying_spot=24500.0, ce_iv=18.0, ce_delta=0.50,
                         ce_oi=1_000_000.0, ce_bid=49.5, ce_ask=50.5):
    """Chain response shaped like real Upstox payload — incl. Greeks."""
    return {
        "status": "success",
        "data": [{
            "expiry": expiry, "strike_price": strike,
            "underlying_spot_price": underlying_spot,
            "call_options": {
                "instrument_key": "NSE_FO|XX",
                "market_data": {"ltp": ce_ltp, "oi": ce_oi, "volume": 50000,
                                "bid_price": ce_bid, "ask_price": ce_ask},
                "option_greeks": {"iv": ce_iv, "delta": ce_delta,
                                  "gamma": 0.0006, "theta": -15.7, "vega": 10.6},
            },
            "put_options": {
                "instrument_key": "NSE_FO|YY",
                "market_data": {"ltp": pe_ltp},
                "option_greeks": {"delta": -0.50},
            },
        }],
    }


def test_get_option_snapshot_returns_full_payload():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(return_value=httpx.Response(
            200, json=_full_chain_response("2026-04-30", 24500.0, 50.0, 60.0),
        ))
        snap = get_option_snapshot("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert isinstance(snap, OptionSnapshot)
    assert snap.premium == 50.0
    assert snap.iv == 18.0
    assert snap.delta == 0.50
    assert snap.theta == -15.7
    assert snap.vega == 10.6
    assert snap.gamma == 0.0006
    assert snap.oi == 1_000_000.0
    assert snap.bid == 49.5
    assert snap.ask == 50.5
    assert snap.underlying_spot == 24500.0


def test_get_option_snapshot_returns_none_for_missing_strike():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(return_value=httpx.Response(
            200, json=_full_chain_response("2026-04-30", 24500.0, 50.0, 60.0),
        ))
        snap = get_option_snapshot("NIFTY", 25000.0, date(2026, 4, 30), "CE")
    assert snap is None


def test_get_option_snapshot_handles_missing_greeks():
    """Illiquid strikes can come back without an option_greeks block — must
    return a snapshot with premium populated and Greek fields = None, not crash."""
    fixture = {
        "status": "success",
        "data": [{
            "expiry": "2026-04-30", "strike_price": 24500.0,
            "underlying_spot_price": 24500.0,
            "call_options": {"market_data": {"ltp": 50.0}},  # no greeks block
            "put_options":  {"market_data": {"ltp": 60.0}},
        }],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=fixture),
        )
        snap = get_option_snapshot("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert snap is not None
    assert snap.premium == 50.0
    assert snap.iv is None
    assert snap.delta is None


def test_get_option_premium_wrapper_preserves_back_compat():
    """get_option_premium remains a thin wrapper around get_option_snapshot."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(return_value=httpx.Response(
            200, json=_full_chain_response("2026-04-30", 24500.0, 77.0, 88.0),
        ))
        assert get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE") == 77.0


def test_unknown_mcx_commodity_returns_none():
    """MCX_SILVER is not in _INSTRUMENT_KEY → None without HTTP."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        # No mock route → any HTTP call would raise
        spot = get_underlying_spot("MCX_SILVER")
        expiries = get_available_expiries("MCX_SILVER")
        premium = get_option_premium("MCX_SILVER", 100, date(2026, 5, 5), "CE")
    assert spot is None
    assert expiries == []
    assert premium is None
