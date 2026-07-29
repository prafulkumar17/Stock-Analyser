"""
Strike + expiry + underlying helpers.

`pick_atm_strike(underlying, spot)` — round spot to nearest valid strike.
`underlying_for_sector(sector)` — Banking → BANKNIFTY, Commodities → None,
                                  all other sectors → NIFTY.
`pick_expiry(underlying, time_horizon_days, today)` — earliest expiry >= today + horizon
                                                      (falls back to longest available).
"""
from datetime import date, timedelta
from typing import Optional

from src.options.chain_fetcher import get_available_expiries


NIFTY_STRIKE_INTERVAL = 50
BANKNIFTY_STRIKE_INTERVAL = 100
MCX_GOLDM_STRIKE_INTERVAL = 100
MCX_CRUDEOILM_STRIKE_INTERVAL = 10

_STRIKE_INTERVALS: dict[str, int] = {
    "NIFTY":          NIFTY_STRIKE_INTERVAL,
    "BANKNIFTY":      BANKNIFTY_STRIKE_INTERVAL,
    "MCX_GOLDM":      MCX_GOLDM_STRIKE_INTERVAL,
    "MCX_CRUDEOILM": MCX_CRUDEOILM_STRIKE_INTERVAL,
}


def strike_interval_for(underlying: str) -> int:
    """Gap between adjacent strikes for this underlying.

    Exposed so callers can judge whether a spot discrepancy is large enough to
    have picked the wrong ATM strike (see levels.validate_option_leg).
    """
    return _STRIKE_INTERVALS.get(underlying, NIFTY_STRIKE_INTERVAL)


def pick_atm_strike(underlying: str, spot: float) -> int:
    """Round spot to the nearest valid strike for this underlying."""
    interval = strike_interval_for(underlying)
    # Banker's rounding (Python's default round)
    return int(round(spot / interval) * interval)


def underlying_for_sector(sector: str) -> Optional[str]:
    """Map an equity sector tag to an index option underlying."""
    if sector == "Banking":
        return "BANKNIFTY"
    if sector == "Commodities":
        return None  # No MCX index option in NSE chain
    return "NIFTY"


_SHORT_HORIZON_DAYS = 5  # <= this → pick the nearest weekly expiry (per spec)


def pick_expiry(
    underlying: str, time_horizon_days: int, today: date,
) -> Optional[date]:
    """
    Select an expiry appropriate for the given horizon.

    For MCX commodity options (underlying.startswith("MCX_")):
        Always picks the earliest expiry >= today + horizon. Commodity options
        are monthly only — there's no weekly cadence to bias toward.

    For NSE index options:
        Short horizon (≤5 days): earliest expiry strictly after today
        (nearest weekly expiry is sufficient for a short-dated trade).
        Longer horizon (>5 days): earliest expiry >= today + time_horizon_days.

    Falls back to the longest available when the horizon exceeds all expiries.
    Returns None if no expiries are available.
    """
    available = get_available_expiries(underlying)
    if not available:
        return None

    if underlying.startswith("MCX_"):
        # Commodity options: monthly only, no short-horizon weekly bias
        target = today + timedelta(days=time_horizon_days)
        for exp in available:
            if exp >= target:
                return exp
        return available[-1]

    # NSE index options: weekly + monthly cadence
    if time_horizon_days <= _SHORT_HORIZON_DAYS:
        # Nearest future expiry (weekly)
        for exp in available:
            if exp > today:
                return exp
        return available[-1]

    target = today + timedelta(days=time_horizon_days)
    for exp in available:
        if exp >= target:
            return exp
    return available[-1]
