"""
Daily-close price fetcher with per-day in-memory cache.

The cache is keyed by (ticker, today_date) so the first call on a day hits
yfinance and subsequent calls on the same day return the cached value.
This keeps yfinance traffic minimal for the daily MTM job iterating ~50
open positions.
"""
from datetime import date
from typing import Optional

import yfinance as yf


_CACHE: dict[tuple[str, date], Optional[float]] = {}


def get_close_price(ticker: str) -> Optional[float]:
    """
    Return today's close price for ticker, or None on missing data / errors.

    Cached per (ticker, today_date) — first call on a day fetches from
    yfinance, subsequent calls return the cached value.
    """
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
