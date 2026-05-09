"""
Equity ticker -> Upstox instrument_key resolver.

Upstox publishes a daily JSON.gz of all instruments at the URL below. We
download once per UTC day, build a {(segment, tradingsymbol): instrument_key}
map, and answer lookups from cache. Only NSE_EQ and BSE_EQ segments are
exposed (Phase 1 scope: equity orders only). Index/option keys live elsewhere.
"""
import gzip
import io
import json
import logging
from datetime import date
from typing import Optional

import httpx


logger = logging.getLogger(__name__)


_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
)


# Cache: (date, ticker_with_suffix) -> instrument_key (or None for negative cache)
# We keep a single per-day map of all keys, plus a guard on the load date.
_LOADED_DATE: Optional[date] = None
_KEY_BY_TICKER: dict[str, str] = {}


def _reset_cache_for_tests() -> None:
    """Clear caches between tests."""
    global _LOADED_DATE, _KEY_BY_TICKER
    _LOADED_DATE = None
    _KEY_BY_TICKER = {}


def _fetch_instruments() -> Optional[list[dict]]:
    """
    Download and parse the Upstox instruments dump. Returns a list of dicts
    or None on any failure.
    """
    try:
        resp = httpx.get(_INSTRUMENTS_URL, timeout=30.0)
        resp.raise_for_status()
        with gzip.GzipFile(fileobj=io.BytesIO(resp.content)) as f:
            return json.load(f)
    except Exception as e:
        logger.warning("[instruments] failed to fetch: %s", e)
        return None


def _ensure_loaded() -> bool:
    """Lazily load today's instruments file. Returns True if cache is ready."""
    global _LOADED_DATE, _KEY_BY_TICKER
    today = date.today()
    if _LOADED_DATE == today and _KEY_BY_TICKER:
        return True

    rows = _fetch_instruments()
    if rows is None:
        return False

    new_map: dict[str, str] = {}
    for r in rows:
        segment = r.get("segment")
        tsym = r.get("tradingsymbol")
        ikey = r.get("instrument_key")
        if not (segment and tsym and ikey):
            continue
        if segment == "NSE_EQ":
            new_map[f"{tsym}.NS"] = ikey
        elif segment == "BSE_EQ":
            new_map[f"{tsym}.BO"] = ikey

    _KEY_BY_TICKER = new_map
    _LOADED_DATE = today
    return True


def equity_instrument_key(ticker: str) -> Optional[str]:
    """
    Resolve an exchange ticker to an Upstox instrument_key for equity orders.

    Examples:
      RELIANCE.NS -> NSE_EQ|INE002A01018
      RELIANCE.BO -> BSE_EQ|INE002A01018
      Unknown / non-equity ticker -> None
    """
    if not _ensure_loaded():
        return None
    return _KEY_BY_TICKER.get(ticker)
