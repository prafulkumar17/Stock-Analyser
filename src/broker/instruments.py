"""
Ticker -> Upstox instrument_key resolvers.

Upstox publishes a daily JSON.gz of all instruments at the URL below. We
download once per UTC day, build per-segment lookup maps, and answer
lookups from cache.

Two resolvers are exposed:
  - equity_instrument_key("RELIANCE.NS") -> NSE_EQ / BSE_EQ key for orders.
  - mcx_instrument_key("MCX_GOLD")       -> the near-month MCX_FO FUT key
                                            for spot-price queries.
"""
import gzip
import io
import json
import logging
from datetime import date, datetime
from typing import Optional

import httpx


logger = logging.getLogger(__name__)


_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
)


# Per-day caches, populated together by _ensure_loaded().
# Equity map:  ticker_with_suffix -> instrument_key
# MCX FUT map: brain ticker (e.g. "MCX_GOLD") -> instrument_key of nearest
#              active futures contract (computed at load time, valid for the day).
_LOADED_DATE: Optional[date] = None
_KEY_BY_TICKER: dict[str, str] = {}
_MCX_KEY_BY_TICKER: dict[str, str] = {}


def _reset_cache_for_tests() -> None:
    """Clear caches between tests."""
    global _LOADED_DATE, _KEY_BY_TICKER, _MCX_KEY_BY_TICKER
    _LOADED_DATE = None
    _KEY_BY_TICKER = {}
    _MCX_KEY_BY_TICKER = {}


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
    """Lazily load today's instruments file. Returns True if caches are ready."""
    global _LOADED_DATE, _KEY_BY_TICKER, _MCX_KEY_BY_TICKER
    today = date.today()
    if _LOADED_DATE == today and (_KEY_BY_TICKER or _MCX_KEY_BY_TICKER):
        return True

    rows = _fetch_instruments()
    if rows is None:
        return False

    eq_map: dict[str, str] = {}
    # asset_symbol -> list of (expiry_ms, instrument_key) for FUT only
    mcx_futures: dict[str, list[tuple[int, str]]] = {}
    for r in rows:
        segment = r.get("segment")
        ikey = r.get("instrument_key")
        if not (segment and ikey):
            continue

        if segment == "NSE_EQ":
            # Upstox renamed `tradingsymbol` -> `trading_symbol` at some point.
            # Accept both shapes so test fixtures and the live dump both work.
            tsym = r.get("trading_symbol") or r.get("tradingsymbol")
            if tsym:
                eq_map[f"{tsym}.NS"] = ikey
        elif segment == "BSE_EQ":
            tsym = r.get("trading_symbol") or r.get("tradingsymbol")
            if tsym:
                eq_map[f"{tsym}.BO"] = ikey
        elif (segment == "MCX_FO"
              and r.get("instrument_type") == "FUT"
              and r.get("asset_symbol")):
            mcx_futures.setdefault(r["asset_symbol"], []).append(
                (int(r.get("expiry") or 0), ikey)
            )

    # Pick the near-month active FUT per underlying.
    now_ms = int(datetime.now().timestamp() * 1000)
    mcx_map: dict[str, str] = {}
    for asset_symbol, contracts in mcx_futures.items():
        active = sorted(
            (c for c in contracts if c[0] >= now_ms),
            key=lambda c: c[0],
        )
        if active:
            mcx_map[f"MCX_{asset_symbol}"] = active[0][1]

    _KEY_BY_TICKER = eq_map
    _MCX_KEY_BY_TICKER = mcx_map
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


def mcx_instrument_key(brain_ticker: str) -> Optional[str]:
    """
    Resolve a brain MCX ticker (e.g. 'MCX_GOLD') to the Upstox instrument_key
    of the near-month active FUT contract — used for spot-price queries.

    Returns None when:
      - brain_ticker doesn't start with 'MCX_'
      - the underlying isn't traded on Upstox MCX_FO
      - all available contracts have already expired
    """
    if not brain_ticker.startswith("MCX_"):
        return None
    if not _ensure_loaded():
        return None
    return _MCX_KEY_BY_TICKER.get(brain_ticker)
