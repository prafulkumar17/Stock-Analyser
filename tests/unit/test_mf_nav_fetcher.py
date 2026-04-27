"""Tests for the mfapi.in NAV fetcher with per-day cache."""
from datetime import date
from unittest.mock import patch

import respx
import httpx

from src.mf.nav_fetcher import (
    get_nav, get_nav_history, _NAV_CACHE, _HISTORY_CACHE,
)


def setup_function():
    """Clear caches before each test."""
    _NAV_CACHE.clear()
    _HISTORY_CACHE.clear()


def _fake_mfapi_response(history_pairs):
    """Build an mfapi.in-shaped JSON response.

    history_pairs: list of (date_str, nav_str) tuples, latest first.
    """
    return {
        "meta": {"scheme_code": "120323", "scheme_name": "Test Fund"},
        "data": [{"date": d, "nav": n} for d, n in history_pairs],
        "status": "SUCCESS",
    }


def test_get_nav_returns_latest():
    fixture = _fake_mfapi_response([
        ("27-04-2026", "478.50"),
        ("26-04-2026", "475.00"),
    ])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        nav = get_nav("120323")
    assert nav == 478.50


def test_get_nav_caches_within_same_day():
    fixture = _fake_mfapi_response([("27-04-2026", "478.50")])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        route = mock.get("/mf/120323").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        get_nav("120323")
        get_nav("120323")
    assert route.call_count == 1


def test_get_nav_returns_none_on_404():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/999999").mock(return_value=httpx.Response(404))
        nav = get_nav("999999")
    assert nav is None


def test_get_nav_returns_none_on_empty_data():
    fixture = {"meta": {}, "data": [], "status": "SUCCESS"}
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        nav = get_nav("120323")
    assert nav is None


def test_get_nav_returns_none_on_network_error():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(side_effect=httpx.ConnectError("boom"))
        nav = get_nav("120323")
    assert nav is None


def test_get_nav_history_returns_navs_within_window():
    fixture = _fake_mfapi_response([
        (f"{(28-i):02d}-04-2026", f"{478.50 - i * 0.5:.2f}")
        for i in range(10)
    ])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        navs = get_nav_history("120323", days=10)
    assert len(navs) == 10
    assert isinstance(navs[0], float)


def test_get_nav_history_returns_empty_on_404():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/999999").mock(return_value=httpx.Response(404))
        navs = get_nav_history("999999", days=365)
    assert navs == []
