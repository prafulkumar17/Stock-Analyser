"""
Market-regime filter: is the broad market (NIFTY 50) in an uptrend?

Long (BUY) signals lost heavily in the paper history while the market was flat/
down; shorts were roughly flat. This gate lets callers suppress new BUY entries
when NIFTY is below its N-day moving average (a simple trend proxy), while
leaving SELL/short signals alone.

`market_regime_bullish` returns True (uptrend), False (downtrend), or None when
it can't be determined — callers should FAIL OPEN on None (don't block trades
just because the data fetch failed).
"""
from __future__ import annotations

import logging
import os
from typing import Callable, Optional


logger = logging.getLogger(__name__)

REGIME_MA_DAYS = int(os.getenv("REGIME_MA_DAYS", "50"))


def _default_nifty_closes() -> list[float]:
    """Recent NIFTY 50 daily closes (oldest -> newest). Best-effort via yfinance."""
    import yfinance as yf

    data = yf.download("^NSEI", period="6mo", progress=False)
    if data is None or data.empty:
        return []
    close = data["Close"]
    # yfinance now returns multi-index columns even for a single ticker, so
    # data["Close"] can be a DataFrame (ndim 2) rather than a Series. Collapse
    # it to the single close column before listing.
    if getattr(close, "ndim", 1) == 2:
        close = close.iloc[:, 0]
    return [float(x) for x in close.dropna().tolist()]


def market_regime_bullish(
    fetch_closes: Optional[Callable[[], list[float]]] = None,
    ma_days: Optional[int] = None,
) -> Optional[bool]:
    """
    True if the latest NIFTY close is at/above its `ma_days` moving average
    (uptrend), False if below (downtrend), None if undeterminable.

    `fetch_closes` is injectable for tests; defaults to a live yfinance fetch.
    """
    n = ma_days or REGIME_MA_DAYS
    try:
        closes = (fetch_closes or _default_nifty_closes)()
    except Exception as e:  # pragma: no cover - network/dep dependent
        logger.warning("[market_regime] NIFTY fetch failed: %s", e)
        return None
    if not closes or len(closes) < n:
        return None
    ma = sum(closes[-n:]) / n
    return float(closes[-1]) >= ma
