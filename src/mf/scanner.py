"""
MF scanner: Sharpe ratio computation + top-1-per-sector picker.

`sharpe_ratio(navs)` — annualised Sharpe from a list of NAVs (oldest first).
`pick_top_for_sector(sector, db)` — returns the highest-Sharpe scheme in the
sector, skipping schemes that already have an open paper_trade.
"""
import math
from typing import Optional

from sqlalchemy.orm import Session

from src.mf.universe import schemes_for_sector
from src.mf.nav_fetcher import get_nav_history
from src.data.database import PaperTrade


RISK_FREE_RATE = 0.07              # 7% (Indian 10-yr G-Sec proxy)
MIN_HISTORY_DAYS = 250             # Need ~1 year of trading days
TRADING_DAYS_PER_YEAR = 252


def sharpe_ratio(navs: list[float]) -> float:
    """
    Compute annualised Sharpe ratio from a list of NAVs (oldest first).

    Sharpe = (annualised_return − risk_free_rate) / annualised_volatility

    Returns:
      - float('-inf') if history is too short (< MIN_HISTORY_DAYS NAVs)
      - 0.0 if volatility is exactly zero (constant NAV)
      - real number otherwise
    """
    if len(navs) < MIN_HISTORY_DAYS:
        return float("-inf")

    # Daily returns
    returns: list[float] = []
    for i in range(1, len(navs)):
        if navs[i - 1] <= 0:
            continue
        returns.append(navs[i] / navs[i - 1] - 1.0)

    if len(returns) < 2:
        return float("-inf")

    n = len(returns)
    mean = sum(returns) / n
    variance = sum((r - mean) ** 2 for r in returns) / (n - 1)
    std = math.sqrt(variance)

    if std == 0.0:
        return 0.0

    annualised_return = mean * TRADING_DAYS_PER_YEAR
    annualised_vol = std * math.sqrt(TRADING_DAYS_PER_YEAR)
    return (annualised_return - RISK_FREE_RATE) / annualised_vol


def _has_open_position(scheme_code: str, db: Session) -> bool:
    """True if there's already an open paper_trade for this scheme."""
    return db.query(PaperTrade).filter_by(
        mf_scheme_code=scheme_code, status="open"
    ).first() is not None


def pick_top_for_sector(sector: str, db: Session) -> Optional[dict]:
    """
    Pick the top-1 fund (by Sharpe) for the given sector.

    Returns a dict with all the universe fields plus:
      - sharpe: float (the computed Sharpe)
      - latest_nav: float (today's NAV)
    Returns None if no eligible fund exists for the sector.
    """
    candidates = schemes_for_sector(sector)
    if not candidates:
        return None

    scored: list[tuple[float, dict, float]] = []  # (sharpe, scheme, latest_nav)
    for scheme in candidates:
        scheme_code = scheme["scheme_code"]
        if _has_open_position(scheme_code, db):
            continue

        history = get_nav_history(scheme_code, days=365)
        if len(history) < MIN_HISTORY_DAYS:
            continue

        s = sharpe_ratio(history)
        if s == float("-inf"):
            continue

        latest_nav = history[-1]
        scored.append((s, scheme, latest_nav))

    if not scored:
        return None

    # Pick highest Sharpe; tie-break by highest annualised return (proxy: latest NAV vs first)
    scored.sort(key=lambda t: (t[0], t[2]), reverse=True)
    top_sharpe, top_scheme, top_nav = scored[0]
    return {
        **top_scheme,
        "sharpe": top_sharpe,
        "latest_nav": top_nav,
    }
