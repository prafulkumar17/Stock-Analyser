"""
Spot-price fetcher with short-TTL in-memory cache.

Lookup order: Upstox first (real-time LTP), yfinance fallback. Upstox is
preferred because (a) yfinance has no MCX listings — every MCX_* call would
otherwise drop, and (b) yfinance has been throttling Indian equities. yfinance
remains as the fallback for tickers we can't resolve in Upstox's instrument
dump (off-list NSE/BSE names, indices like ^NSEI, etc.).

The cache is keyed by ticker and stores (price, fetched_at_unix). Reads
within _CACHE_TTL_SEC return cached; older reads refetch. The TTL is short
(30s) on purpose: a bot opening trades or evaluating stops needs prices that
reflect actual intraday movement, not the morning LTP. Within a single
scheduler tick (multiple tickers fetched in <1s) the cache still amortizes,
but two ticks 5 min apart will see real price movement.
"""
import re
import time
from typing import Optional

import yfinance as yf

from src.broker.instruments import equity_instrument_key, mcx_instrument_key
from src.broker.upstox_client import get_spot as upstox_get_spot


_CACHE_TTL_SEC = 30.0
_CACHE: dict[str, tuple[Optional[float], float]] = {}

# Bare equity-style ticker = ALL CAPS letters/digits/&, no dot/dash/underscore/caret.
# Examples: INFY, RELIANCE, M&M. NOT: INFY.NS (has dot), MCX_CRUDE (underscore),
# BANKNIFTY-52000-PE-2026-05-28 (dash), ^NSEI (caret).
_BARE_INDIAN_EQUITY = re.compile(r"^[A-Z][A-Z0-9&]{0,12}$")
_SUFFIXED_EQUITY = re.compile(r"^[A-Z][A-Z0-9&\-]{0,15}\.(NS|BO)$")


def _normalize_ticker(ticker: str) -> str:
    """
    Defensive normalization at the price-fetch boundary.

    Bare Indian-equity-shaped tickers like 'INFY' get an '.NS' suffix appended.
    Without this, yfinance silently resolves 'INFY' to the NYSE ADR (~$22 USD)
    and the caller treats the USD price as INR. Found 2026-04-29 — a smoke-test
    BrainCall with ticker='INFY' produced an entry_price of ₹12.25 instead of
    the actual NSE close near ₹1,500.

    Tickers that already carry an exchange suffix (.NS, .BO), commodity codes
    (MCX_*), option symbols (with dashes), or indices (^NSEI) pass through
    unchanged.
    """
    if _BARE_INDIAN_EQUITY.match(ticker):
        return ticker + ".NS"
    return ticker


def _resolve_upstox_key(ticker: str) -> Optional[str]:
    """Map a normalized brain ticker to an Upstox instrument_key, or None."""
    if ticker.startswith("MCX_"):
        return mcx_instrument_key(ticker)
    if _SUFFIXED_EQUITY.match(ticker):
        return equity_instrument_key(ticker)
    return None


def get_close_price(ticker: str) -> Optional[float]:
    """
    Return the latest spot price for ticker, or None on missing data / errors.

    Tries Upstox LTP first; falls back to yfinance when the ticker isn't in
    Upstox's instrument map (off-list equities, indices, options) or when the
    Upstox spot endpoint returns None. Cached for _CACHE_TTL_SEC (default 30s)
    per normalized ticker so that bursts of lookups within a single scheduler
    tick are amortized while still tracking intraday price movement.
    """
    normalized = _normalize_ticker(ticker)
    now = time.time()
    cached = _CACHE.get(normalized)
    if cached is not None and (now - cached[1]) < _CACHE_TTL_SEC:
        return cached[0]

    price: Optional[float] = None

    upstox_key = _resolve_upstox_key(normalized)
    if upstox_key:
        try:
            price = upstox_get_spot(upstox_key)
        except Exception as e:
            print(f"[price_fetcher] upstox {normalized} fetch failed: {e}")

    if price is None:
        try:
            hist = yf.Ticker(normalized).history(period="1d")
            if hist is not None and not hist.empty:
                price = float(hist["Close"].iloc[-1])
        except Exception as e:
            print(f"[price_fetcher] {normalized} fetch failed: {e}")

    _CACHE[normalized] = (price, now)
    return price
