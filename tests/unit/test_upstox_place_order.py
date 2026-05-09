"""Tests for upstox_client.place_order."""
import httpx
import pytest
import respx

from src.broker.upstox_client import place_order


@pytest.fixture(autouse=True)
def _set_token(monkeypatch):
    monkeypatch.setenv("UPSTOX_SANDBOX_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("UPSTOX_SANDBOX_BASE_URL", "https://api-sandbox.upstox.com")


@respx.mock
def test_place_order_happy_path_returns_parsed_dict():
    route = respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(200, json={
            "status": "success",
            "data": {"order_id": "abc-123"},
        })
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )

    assert result == {"status": "success", "data": {"order_id": "abc-123"}}
    assert route.called
    sent = route.calls.last.request
    assert sent.headers["Authorization"] == "Bearer test-token"
    body = sent.read().decode()
    assert '"instrument_token":"NSE_EQ|INE002A01018"' in body or \
           '"instrument_token": "NSE_EQ|INE002A01018"' in body
    assert '"quantity":10' in body or '"quantity": 10' in body
    assert '"transaction_type":"BUY"' in body or '"transaction_type": "BUY"' in body
    assert '"order_type":"MARKET"' in body or '"order_type": "MARKET"' in body


@respx.mock
def test_place_order_returns_none_on_401():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(401, json={"error": "auth"})
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )
    assert result is None


@respx.mock
def test_place_order_returns_none_on_4xx():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(400, json={"error": "bad instrument"})
    )

    result = place_order(
        instrument_key="NSE_EQ|BAD",
        quantity=1,
        transaction_type="BUY",
    )
    assert result is None


@respx.mock
def test_place_order_returns_none_on_network_error():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        side_effect=httpx.ConnectError("boom")
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )
    assert result is None


def test_place_order_returns_none_when_token_missing(monkeypatch):
    monkeypatch.setenv("UPSTOX_SANDBOX_ACCESS_TOKEN", "")
    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )
    assert result is None
