"""
Spot-price fetcher with per-day in-memory cache.

Lookup order: Upstox first (real-time LTP), yfinance fallback. Upstox is
preferred because (a) yfinance has no MCX listings — every MCX_* call would
otherwise drop, and (b) yfinance has been throttling Indian equities. yfinance
remains as the fallback for tickers we can't resolve in Upstox's instrument
dump (off-list NSE/BSE names, indices like ^NSEI, etc.).

The cache is keyed by (ticker, today_date): the first call on a day fetches
fresh, subsequent same-day calls return the cached value. Indirect-import the
upstox + resolver modules so tests can monkeypatch each layer independently.
"""
import re
from datetime import date
from typing import Optional

import yfinance as yf

from src.broker.instruments import equity_instrument_key, mcx_instrument_key
from src.broker.upstox_client import get_spot as upstox_get_spot


_CACHE: dict[tuple[str, date], Optional[float]] = {}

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
    Return today's spot price for ticker, or None on missing data / errors.

    Tries Upstox LTP first; falls back to yfinance when the ticker isn't in
    Upstox's instrument map (off-list equities, indices, options) or when the
    Upstox spot endpoint returns None. Cached per (normalized_ticker, today).
    """
    normalized = _normalize_ticker(ticker)
    today = date.today()
    cache_key = (normalized, today)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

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

    _CACHE[cache_key] = price
    return price
