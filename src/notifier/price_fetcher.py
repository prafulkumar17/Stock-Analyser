"""
Daily-close price fetcher with per-day in-memory cache.

The cache is keyed by (ticker, today_date) so the first call on a day hits
yfinance and subsequent calls on the same day return the cached value.
This keeps yfinance traffic minimal for the daily MTM job iterating ~50
open positions.
"""
import re
from datetime import date
from typing import Optional

import yfinance as yf


_CACHE: dict[tuple[str, date], Optional[float]] = {}

# Bare equity-style ticker = ALL CAPS letters/digits/&, no dot/dash/underscore/caret.
# Examples: INFY, RELIANCE, M&M. NOT: INFY.NS (has dot), MCX_CRUDE (underscore),
# BANKNIFTY-52000-PE-2026-05-28 (dash), ^NSEI (caret).
_BARE_INDIAN_EQUITY = re.compile(r"^[A-Z][A-Z0-9&]{0,12}$")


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


def get_close_price(ticker: str) -> Optional[float]:
    """
    Return today's close price for ticker, or None on missing data / errors.

    Cached per (ticker, today_date) — first call on a day fetches from
    yfinance, subsequent calls return the cached value.
    """
    ticker = _normalize_ticker(ticker)
    today = date.today()
    cache_key = (ticker, today)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    price: Optional[float] = None
    try:
        hist = yf.Ticker(ticker).history(period="1d")
        if hist is not None and not hist.empty:
            price = float(hist["Close"].iloc[-1])
    except Exception as e:
        print(f"[price_fetcher] {ticker} fetch failed: {e}")
        price = None

    _CACHE[cache_key] = price
    return price
