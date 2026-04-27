"""Tests for the Upstox broker REST client."""
from datetime import date

import httpx
import pytest
import respx


# Used by every test to ensure a non-empty token is present
@pytest.fixture(autouse=True)
def _set_token(monkeypatch):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token-123")
    monkeypatch.setenv("UPSTOX_BASE_URL", "https://api.upstox.com")


def _fake_chain_response(strikes=None, expiry="2026-04-30"):
    """Build an Upstox /v2/option/chain response."""
    strikes = strikes or [
        {"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0},
        {"strike": 24550.0, "ce_ltp": 30.0, "pe_ltp": 80.0},
    ]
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


def test_get_chain_for_expiry_happy_path():
    from src.broker.upstox_client import get_chain_for_expiry
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is not None
    assert result["status"] == "success"
    assert len(result["data"]) == 2
    assert result["data"][0]["strike_price"] == 24500.0


def test_get_chain_for_expiry_returns_none_on_401(caplog):
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(401, json={"error": "expired"})
        )
        with caplog.at_level("ERROR"):
            result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None
    assert any("AUTH FAILED" in r.message for r in caplog.records)


def test_get_chain_for_expiry_returns_none_on_5xx():
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(503)
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None


def test_get_chain_for_expiry_returns_none_on_network_error():
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            side_effect=httpx.ConnectError("boom")
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None


def test_get_chain_for_expiry_returns_none_when_token_missing(monkeypatch, caplog):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    from src.broker.upstox_client import get_chain_for_expiry
    with caplog.at_level("WARNING"):
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None
    assert any("no access token" in r.message for r in caplog.records)


def test_get_spot_happy_path():
    from src.broker.upstox_client import get_spot
    # Upstox uses ':' as separator in response keys, '|' in request
    fixture = {
        "status": "success",
        "data": {
            "NSE_INDEX:Nifty 50": {"last_price": 24523.75, "instrument_token": "..."}
        },
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot == 24523.75


def test_get_spot_returns_none_on_failure():
    from src.broker.upstox_client import get_spot
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(401)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None


def test_get_spot_returns_none_when_data_missing():
    from src.broker.upstox_client import get_spot
    fixture = {"status": "success", "data": {}}
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None
