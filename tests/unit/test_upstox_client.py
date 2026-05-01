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


def test_get_spot_returns_none_on_401():
    from src.broker.upstox_client import get_spot
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(401)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None


def test_get_spot_returns_none_when_data_is_empty():
    from src.broker.upstox_client import get_spot
    fixture = {"status": "success", "data": {}}
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None


def test_get_spot_returns_none_when_last_price_missing():
    """Single value present but missing last_price key → None (not crash)."""
    from src.broker.upstox_client import get_spot
    fixture = {
        "status": "success",
        "data": {
            "NSE_INDEX:Nifty 50": {"instrument_token": "abc"}  # no last_price
        },
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None


def test_get_expiries_returns_sorted_unique_dates():
    from src.broker.upstox_client import get_expiries
    # Upstox /v2/option/contract returns one row per (expiry, strike, CE|PE)
    # so the same expiry repeats many times; we must dedupe.
    fixture = {
        "status": "success",
        "data": [
            {"expiry": "2026-05-29", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-29", "strike_price": 24500, "instrument_type": "PE"},
            {"expiry": "2026-04-30", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24550, "instrument_type": "CE"},
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == [
        date(2026, 4, 30), date(2026, 5, 8), date(2026, 5, 29),
    ]


def test_get_expiries_returns_empty_on_failure():
    from src.broker.upstox_client import get_expiries
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(503)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == []


def test_get_expiries_skips_unparseable_dates():
    from src.broker.upstox_client import get_expiries
    fixture = {
        "status": "success",
        "data": [
            {"expiry": "2026-04-30", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "garbage",    "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24500, "instrument_type": "CE"},
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == [date(2026, 4, 30), date(2026, 5, 8)]


from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd


def _fake_candles_response(rows=None):
    rows = rows or [
        ["2026-04-26T00:00:00+05:30", 71200.0, 71500.0, 71100.0, 71400.0, 1234, 5678],
        ["2026-04-27T00:00:00+05:30", 71400.0, 71800.0, 71300.0, 71750.0, 1500, 6000],
        ["2026-04-28T00:00:00+05:30", 71750.0, 72000.0, 71600.0, 71900.0, 1100, 5800],
        ["2026-04-29T00:00:00+05:30", 71900.0, 72100.0, 71800.0, 72050.0,  900, 5500],
        ["2026-04-30T00:00:00+05:30", 72050.0, 72300.0, 71900.0, 72200.0, 1300, 5900],
    ]
    return {"status": "success", "data": {"candles": rows}}


def test_get_historical_candles_happy_path():
    from src.broker.upstox_client import get_historical_candles
    fixture = _fake_candles_response()
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/MCX_FO%7C.+/day/.+/.+").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        df = get_historical_candles(
            "MCX_FO|GOLDABC", from_date=date(2026, 4, 26), to_date=date(2026, 4, 30)
        )
    assert isinstance(df, pd.DataFrame)
    assert list(df.columns) == ["open", "high", "low", "close", "volume", "oi"]
    assert len(df) == 5
    assert df.index.tz is not None
    assert str(df.index.tz) == "Asia/Kolkata"
    assert df.index.is_monotonic_increasing
    assert df["close"].iloc[-1] == 72200.0


def test_get_historical_candles_returns_empty_on_401(caplog):
    from src.broker.upstox_client import get_historical_candles
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/.+").mock(
            return_value=httpx.Response(401, json={"error": "expired"})
        )
        with caplog.at_level("WARNING"):
            df = get_historical_candles("MCX_FO|GOLDABC")
    assert df.empty
    assert any("upstox_client" in r.name for r in caplog.records)


def test_get_historical_candles_returns_empty_on_5xx():
    from src.broker.upstox_client import get_historical_candles
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/.+").mock(
            return_value=httpx.Response(503)
        )
        df = get_historical_candles("MCX_FO|GOLDABC")
    assert df.empty


def test_get_historical_candles_returns_empty_on_network_error():
    from src.broker.upstox_client import get_historical_candles
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/.+").mock(
            side_effect=httpx.ConnectError("boom")
        )
        df = get_historical_candles("MCX_FO|GOLDABC")
    assert df.empty


def test_get_historical_candles_returns_empty_when_candles_missing():
    from src.broker.upstox_client import get_historical_candles
    fixture = {"status": "success", "data": {"candles": []}}
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/.+").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        df = get_historical_candles("MCX_FO|GOLDABC")
    assert df.empty


def test_get_historical_candles_default_date_range_is_90_days():
    from src.broker.upstox_client import get_historical_candles
    captured = {}

    def _capture(request):
        captured["path"] = request.url.path
        return httpx.Response(200, json=_fake_candles_response())

    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get(url__regex=r"/v2/historical-candle/.+").mock(side_effect=_capture)
        get_historical_candles("MCX_FO|GOLDABC")

    parts = captured["path"].split("/")
    assert parts[4] == "day"
    to_date = datetime.fromisoformat(parts[5]).date()
    from_date = datetime.fromisoformat(parts[6]).date()
    assert (to_date - from_date).days == 90
