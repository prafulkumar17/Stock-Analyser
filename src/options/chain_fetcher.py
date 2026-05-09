"""
Index option chain facade for NIFTY + BankNIFTY.

Public interface unchanged from the previous NSE-backed version. Internally
delegates to src.broker.upstox_client. Maps friendly names ('NIFTY',
'BANKNIFTY') to Upstox instrument keys, and owns three per-day caches
(success-only — failures are never cached so they retry on the next call).
"""
import logging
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

# Per-day caches, success-only.
_SPOT_CACHE:   dict[tuple[str, date], float] = {}
_EXPIRY_CACHE: dict[tuple[str, date], list[date]] = {}
_CHAIN_CACHE:  dict[tuple[str, date, date], dict] = {}


def get_underlying_spot(underlying: str) -> Optional[float]:
    """Current spot value of the underlying index. None on any failure."""
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    today = date.today()
    key = (underlying, today)
    if key in _SPOT_CACHE:
        return _SPOT_CACHE[key]
    spot = get_spot(instrument)
    if spot is not None:
        _SPOT_CACHE[key] = spot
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


def get_option_premium(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[float]:
    """
    Last traded price for a specific contract.
    `option_type` is 'CE' or 'PE'. Returns None if contract not in chain.
    """
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    today = date.today()
    cache_key = (underlying, expiry, today)
    chain = _CHAIN_CACHE.get(cache_key)
    if chain is None:
        chain = get_chain_for_expiry(instrument, expiry)
        if chain is None:
            return None
        _CHAIN_CACHE[cache_key] = chain

    rows = chain.get("data", []) or []
    for row in rows:
        if float(row.get("strike_price", -1)) != float(strike):
            continue
        leg_key = "call_options" if option_type == "CE" else "put_options"
        leg = row.get(leg_key) or {}
        market = leg.get("market_data") or {}
        price = market.get("ltp")
        if price is None:
            return None
        try:
            return float(price)
        except (ValueError, TypeError):
            return None
    return None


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
