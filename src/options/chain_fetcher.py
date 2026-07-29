"""
Index option chain facade for NIFTY + BankNIFTY.

Public interface: get_underlying_spot, get_available_expiries,
get_option_premium (back-compat thin wrapper), get_option_snapshot (full
decision-support payload incl. Greeks/IV/OI/bid-ask/underlying spot).

Three caches, success-only (failures never cached so they retry):
  - _EXPIRY_CACHE: per-day. Expiry list is genuinely static within a day.
  - _SPOT_CACHE / _CHAIN_CACHE: short-TTL (CHAIN_CACHE_TTL_SEC). Intraday
    premium and Greek movement is the whole point of capturing snapshots,
    so a 24h cache here defeats the purpose.
"""
import logging
import time
from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.broker.upstox_client import (
    get_chain_for_expiry, get_spot, get_expiries,
)


logger = logging.getLogger(__name__)


_INSTRUMENT_KEY = {
    "NIFTY":         "NSE_INDEX|Nifty 50",
    "BANKNIFTY":     "NSE_INDEX|Nifty Bank",
    "MCX_GOLDM":     "MCX_FO|Goldm",
    "MCX_CRUDEOILM": "MCX_FO|Crudeoilm",
}

CHAIN_CACHE_TTL_SEC = 30.0

# Caches: success-only.
# _EXPIRY_CACHE stays per-day; _SPOT_CACHE / _CHAIN_CACHE store (value, ts_unix)
# so reads can check freshness against CHAIN_CACHE_TTL_SEC.
_SPOT_CACHE:   dict[str, tuple[float, float]] = {}
_EXPIRY_CACHE: dict[tuple[str, date], list[date]] = {}
_CHAIN_CACHE:  dict[tuple[str, date], tuple[dict, float]] = {}


@dataclass(frozen=True)
class OptionSnapshot:
    """Decision-support payload for one option leg at one point in time."""
    premium: float
    underlying_spot: Optional[float]
    iv: Optional[float]
    delta: Optional[float]
    gamma: Optional[float]
    theta: Optional[float]
    vega: Optional[float]
    oi: Optional[float]
    volume: Optional[float]
    bid: Optional[float]
    ask: Optional[float]


def instrument_key_for(underlying: str) -> Optional[str]:
    """Upstox instrument key for an underlying, or None if unmapped.

    Exposed so other modules (e.g. options.atr) can pull candles for the same
    instruments this facade quotes, without duplicating the mapping.
    """
    return _INSTRUMENT_KEY.get(underlying)


def get_underlying_spot(underlying: str) -> Optional[float]:
    """Current spot value of the underlying index. None on any failure.

    Cached for CHAIN_CACHE_TTL_SEC so adjacent calls in a single scheduler
    tick share a fetch; intraday spot movement is otherwise visible.
    """
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    now = time.time()
    cached = _SPOT_CACHE.get(underlying)
    if cached is not None and (now - cached[1]) < CHAIN_CACHE_TTL_SEC:
        return cached[0]
    spot = get_spot(instrument)
    if spot is not None:
        _SPOT_CACHE[underlying] = (spot, now)
    return spot


def get_available_expiries(underlying: str) -> list[date]:
    """Available expiry dates, sorted ascending. Empty list on any failure."""
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return []
    today = date.today()
    key = (underlying, today)
    if key in _EXPIRY_CACHE:
        return _EXPIRY_CACHE[key]
    expiries = get_expiries(instrument)
    if expiries:
        _EXPIRY_CACHE[key] = expiries
    return expiries


def _fetch_chain_cached(underlying: str, expiry: date) -> Optional[dict]:
    """Internal: fetch + cache the full Upstox option chain for one expiry."""
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    now = time.time()
    cache_key = (underlying, expiry)
    cached = _CHAIN_CACHE.get(cache_key)
    if cached is not None and (now - cached[1]) < CHAIN_CACHE_TTL_SEC:
        return cached[0]
    chain = get_chain_for_expiry(instrument, expiry)
    if chain is None:
        return None
    _CHAIN_CACHE[cache_key] = (chain, now)
    return chain


def _to_float(v) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def get_option_snapshot(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[OptionSnapshot]:
    """
    Full decision-support payload for a specific option leg.

    Returns None if the underlying is not mapped, the chain fetch fails,
    the strike is not present, or the leg has no LTP. Greek / IV / OI /
    bid / ask fields are best-effort — each is None if the upstream payload
    omits it (Upstox sometimes returns Greeks only for liquid strikes).
    """
    chain = _fetch_chain_cached(underlying, expiry)
    if chain is None:
        return None
    rows = chain.get("data", []) or []
    leg_key = "call_options" if option_type == "CE" else "put_options"
    for row in rows:
        if float(row.get("strike_price", -1)) != float(strike):
            continue
        leg = row.get(leg_key) or {}
        market = leg.get("market_data") or {}
        greeks = leg.get("option_greeks") or {}
        premium = _to_float(market.get("ltp"))
        if premium is None:
            return None
        return OptionSnapshot(
            premium=premium,
            underlying_spot=_to_float(row.get("underlying_spot_price")),
            iv=_to_float(greeks.get("iv")),
            delta=_to_float(greeks.get("delta")),
            gamma=_to_float(greeks.get("gamma")),
            theta=_to_float(greeks.get("theta")),
            vega=_to_float(greeks.get("vega")),
            oi=_to_float(market.get("oi")),
            volume=_to_float(market.get("volume")),
            bid=_to_float(market.get("bid_price")),
            ask=_to_float(market.get("ask_price")),
        )
    return None


def get_option_premium(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[float]:
    """
    Last traded price for a specific contract.
    `option_type` is 'CE' or 'PE'. Returns None if contract not in chain.

    Thin back-compat wrapper around get_option_snapshot — callers that need
    Greeks/IV/OI should use get_option_snapshot directly.
    """
    snap = get_option_snapshot(underlying, strike, expiry, option_type)
    return snap.premium if snap is not None else None


def option_instrument_key(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[str]:
    """
    Resolve a specific option contract to its Upstox instrument_key.

    Reads from the same chain payload used by get_option_premium. Returns
    None if the underlying is not mapped, the chain fetch fails, or the
    requested strike is not present.

    `option_type` is 'CE' (call) or 'PE' (put).
    """
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    chain = get_chain_for_expiry(instrument, expiry)
    if chain is None:
        return None
    side_key = "call_options" if option_type == "CE" else "put_options"
    for row in chain.get("data", []):
        if float(row.get("strike_price", -1)) == float(strike):
            return (row.get(side_key) or {}).get("instrument_key")
    return None
