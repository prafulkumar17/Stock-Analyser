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


def pick_atm_strike(underlying: str, spot: float) -> int:
    """Round spot to the nearest valid strike for this underlying."""
    interval = (NIFTY_STRIKE_INTERVAL if underlying == "NIFTY"
                else BANKNIFTY_STRIKE_INTERVAL)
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
    Select an NSE expiry appropriate for the given horizon.

    Short horizon (≤5 days): earliest expiry strictly after today
    (nearest weekly expiry is sufficient for a short-dated trade).

    Longer horizon (>5 days): earliest expiry >= today + time_horizon_days,
    falling back to the longest available when the horizon exceeds all expiries.

    Returns None if no expiries are available.
    """
    available = get_available_expiries(underlying)
    if not available:
        return None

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
