"""
Per-asset-class allocation guard.

Caps total open notional at 60% equity / 20% MF / 20% options of
LEDGER_STARTING_CAPITAL_INR (default ₹10L). All percentages overridable via
ALLOCATION_*_PCT env vars.

Pure functions — no module state beyond computed constants at import time.
"""
import logging
import os
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.data.database import PaperTrade


logger = logging.getLogger(__name__)


STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))

EQUITY_PCT = float(os.getenv("ALLOCATION_EQUITY_PCT", "0.60"))
MF_PCT     = float(os.getenv("ALLOCATION_MF_PCT", "0.20"))
OPTION_PCT = float(os.getenv("ALLOCATION_OPTION_PCT", "0.20"))


def _check_caps_or_warn(equity_pct: float, mf_pct: float, option_pct: float) -> None:
    """Log a warning if percentages are misconfigured. Does NOT raise."""
    total = equity_pct + mf_pct + option_pct
    if total > 1.0 or any(p > 1.0 for p in (equity_pct, mf_pct, option_pct)):
        logger.warning(
            "[allocation_guard] misconfigured caps: equity=%.2f mf=%.2f option=%.2f "
            "(sum=%.2f) — caps may exceed total capital",
            equity_pct, mf_pct, option_pct, total,
        )


_check_caps_or_warn(EQUITY_PCT, MF_PCT, OPTION_PCT)


CAPS: dict[str, float] = {
    "equity": STARTING_CAPITAL_INR * EQUITY_PCT,
    "mf":     STARTING_CAPITAL_INR * MF_PCT,
    "option": STARTING_CAPITAL_INR * OPTION_PCT,
}


def current_exposure(db: Session) -> dict[str, float]:
    """
    Sum of notional_inr for status='open' trades, grouped by asset_class.
    Returns dict with keys 'equity', 'mf', 'option' — zero for missing classes.
    Unknown asset_class values in the DB are silently ignored.
    """
    rows = (db.query(PaperTrade.asset_class,
                     func.coalesce(func.sum(PaperTrade.notional_inr), 0.0))
              .filter(PaperTrade.status == "open")
              .group_by(PaperTrade.asset_class)
              .all())
    out = {"equity": 0.0, "mf": 0.0, "option": 0.0}
    for asset_class, total in rows:
        if asset_class in out:
            out[asset_class] = float(total)
    return out


def can_open(db: Session, asset_class: str, notional: float) -> bool:
    """
    True if opening a new trade of `notional` INR in `asset_class` would
    keep the per-class total at-or-under its cap. False if it would breach.
    Unknown asset_class returns False defensively (with a logged warning).
    """
    if asset_class not in CAPS:
        logger.warning("[allocation_guard] unknown asset_class=%s", asset_class)
        return False
    cap = CAPS[asset_class]
    current = current_exposure(db)[asset_class]
    return (current + notional) <= cap
