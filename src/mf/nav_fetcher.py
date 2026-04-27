"""
mfapi.in NAV fetcher with per-day in-memory cache.

`get_nav(scheme_code)` returns the latest NAV (cached per (scheme, date)).
`get_nav_history(scheme_code, days)` returns the last N days of NAVs in
chronological order (oldest first).

API: GET https://api.mfapi.in/mf/{scheme_code}
Response shape:
  {
    "meta": {...},
    "data": [{"date": "DD-MM-YYYY", "nav": "478.5000"}, ...],   # latest first
    "status": "SUCCESS"
  }

Failures (404, network errors, empty data) → return None / empty list.
Don't raise — the scanner skips funds gracefully.
"""
from datetime import date
from typing import Optional

import httpx


MFAPI_BASE = "https://api.mfapi.in"

_NAV_CACHE: dict[tuple[str, date], Optional[float]] = {}
_HISTORY_CACHE: dict[tuple[str, date], list[float]] = {}


def _fetch_raw(scheme_code: str) -> Optional[dict]:
    """Fetch raw mfapi.in response. Returns None on any failure."""
    try:
        resp = httpx.get(f"{MFAPI_BASE}/mf/{scheme_code}", timeout=15.0)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception as e:
        print(f"[mf_nav_fetcher] {scheme_code} fetch failed: {e}")
        return None


def get_nav(scheme_code: str) -> Optional[float]:
    """
    Return latest NAV for scheme_code, or None on missing data / errors.
    Cached per (scheme, today_date).
    """
    today = date.today()
    cache_key = (scheme_code, today)
    if cache_key in _NAV_CACHE:
        return _NAV_CACHE[cache_key]

    data = _fetch_raw(scheme_code)
    nav: Optional[float] = None
    if data and data.get("data"):
        try:
            nav = float(data["data"][0]["nav"])
        except (KeyError, ValueError, TypeError):
            nav = None

    _NAV_CACHE[cache_key] = nav
    return nav


def get_nav_history(scheme_code: str, days: int = 365) -> list[float]:
    """
    Return the last `days` days of NAVs in chronological order (oldest first).
    Empty list on failure or insufficient history.
    """
    today = date.today()
    cache_key = (scheme_code, today)
    if cache_key in _HISTORY_CACHE:
        cached = _HISTORY_CACHE[cache_key]
        return cached[-days:] if len(cached) >= days else []

    data = _fetch_raw(scheme_code)
    if not data or not data.get("data"):
        _HISTORY_CACHE[cache_key] = []
        return []

    # mfapi returns latest first; we want oldest first
    raw = data["data"]
    navs: list[float] = []
    for entry in reversed(raw):
        try:
            navs.append(float(entry["nav"]))
        except (KeyError, ValueError, TypeError):
            continue

    _HISTORY_CACHE[cache_key] = navs
    return navs[-days:] if len(navs) >= days else []
