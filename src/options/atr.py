"""
Realised daily ATR% per option underlying, measured from Upstox daily candles.

Why: compute_option_levels sizes the stop/target band off the underlying's
typical daily move. That was a hardcoded per-underlying constant ("NIFTY moves
1.0%/day, always"), so the band never widened in a volatile week or tightened
in a quiet one. This module measures it instead.

    atr_pct = ATR(14, daily candles) / last close

Reuses analysis.technical_indicators.compute_technical_indicators — the same
14-period ATR the MCX decision agent already trades off — so index options and
commodities agree on what ATR means.

Fallback: `atr_pct_for_underlying` returns the hardcoded default from
levels._DEFAULT_ATR_PCT whenever the measurement isn't available (unmapped
underlying, expired token, short history, implausible result). Market-data
trouble must never stop a trade being priced; a slightly stale volatility
assumption is far cheaper than a missing stop.
"""
import logging
import time
from datetime import date, timedelta
from typing import Optional

from src.analysis.technical_indicators import compute_technical_indicators
from src.broker.upstox_client import get_historical_candles
from src.options.chain_fetcher import instrument_key_for
from src.options.levels import default_atr_pct_for_underlying


logger = logging.getLogger(__name__)


# 120 calendar days ~ 85 trading sessions, comfortably above the 50-row
# minimum compute_technical_indicators needs for its longer windows.
_LOOKBACK_DAYS = 120

# Sanity band on the measured value. An index that genuinely moves >15%/day
# doesn't exist; a number outside this means the candles are wrong, and a
# wrong ATR silently mis-sizes every stop.
_MIN_PLAUSIBLE_ATR_PCT = 0.0005   # 0.05%
_MAX_PLAUSIBLE_ATR_PCT = 0.15     # 15%

# Success cache, keyed per (underlying, day). Daily ATR doesn't move intraday,
# so one fetch per underlying per day is enough.
_ATR_CACHE: dict[tuple[str, date], float] = {}

# Failures get a short back-off instead of being retried per leg. An expired
# token makes get_historical_candles block for its full 15s timeout, and the
# emitters price several legs a minute — without this, one dead token stalls
# every option job. Short enough that a refreshed token is picked up quickly.
_FAILURE_BACKOFF_SEC = 300.0
_FAILURE_UNTIL: dict[str, float] = {}


def _back_off(underlying: str) -> None:
    """Arm the failure back-off for `underlying` and report no measurement."""
    _FAILURE_UNTIL[underlying] = time.monotonic() + _FAILURE_BACKOFF_SEC
    return None


def realised_atr_pct(underlying: str) -> Optional[float]:
    """
    14-period ATR as a fraction of spot, from daily candles.

    Returns None if the underlying has no Upstox instrument key, the fetch
    fails, history is too short, or the result is implausible.
    """
    instrument = instrument_key_for(underlying)
    if instrument is None:
        return None

    today = date.today()
    cached = _ATR_CACHE.get((underlying, today))
    if cached is not None:
        return cached

    if time.monotonic() < _FAILURE_UNTIL.get(underlying, 0.0):
        return None

    candles = get_historical_candles(
        instrument,
        interval="day",
        from_date=today - timedelta(days=_LOOKBACK_DAYS),
        to_date=today,
    )
    if candles is None or candles.empty:
        return _back_off(underlying)

    indicators = compute_technical_indicators(candles)
    atr = indicators.get("atr")
    if not atr:
        return _back_off(underlying)

    last_close = float(candles["close"].iloc[-1])
    if last_close <= 0:
        return _back_off(underlying)

    atr_pct = float(atr) / last_close
    if not (_MIN_PLAUSIBLE_ATR_PCT <= atr_pct <= _MAX_PLAUSIBLE_ATR_PCT):
        logger.warning(
            "[atr] implausible ATR%% for %s: %.4f (atr=%s close=%s); ignoring",
            underlying, atr_pct, atr, last_close,
        )
        return _back_off(underlying)

    _ATR_CACHE[(underlying, today)] = atr_pct
    return atr_pct


def atr_pct_for_underlying(underlying: str) -> float:
    """
    Measured daily ATR% for `underlying`, falling back to the educated default.

    Never raises — a market-data failure degrades to the hardcoded constant
    rather than blocking the trade.
    """
    try:
        measured = realised_atr_pct(underlying)
    except Exception as e:
        logger.warning("[atr] measurement failed for %s: %s", underlying, e)
        measured = None
    if measured is not None:
        return measured
    return default_atr_pct_for_underlying(underlying)
