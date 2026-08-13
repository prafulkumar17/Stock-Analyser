"""
Trailing-exit floor for open positions.

Every exit level used to be computed once, at open, from a price snapshot, and
never revised — nothing changed its mind about a position based on what that
position actually did. Measured over 374 closed trades, the book reached
+1,13,239 in peak unrealized profit and converted it to -16,854.

Capture rate by exit reason told the story: closed_target kept 83% of its peak,
closed_time kept 0% of +35,543 across 130 trades, and closed_stop gave back
75,725. The machinery works wherever a level is defined; nowhere else revises.

This module computes the floor. It is deliberately pure — no DB, no clock, no
I/O — so the thresholds can be tested exhaustively and the same logic can serve
both the equity and option paths.
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def trail_floor_inr(
    mfe_inr: Optional[float],
    notional_inr: Optional[float],
    be_arm_pct: float,
    arm_pct: float,
    keep_pct: float,
) -> Optional[float]:
    """
    The P&L floor (in rupees) an open position must stay above.

    Two tiers arm off the peak gain as a percentage of position size:

        peak_pct >= be_arm_pct  ->  floor 0            (exit at entry)
        peak_pct >= arm_pct     ->  floor mfe * keep   (give back 1-keep)

    The floor is the max of the armed tiers, so the breakeven tier acts as a
    hard base that a low `keep_pct` cannot undercut.

    Returns None when nothing is armed or the inputs cannot support the
    calculation — callers must treat None as "the trail has no opinion", not
    as a floor of zero.

    Note the two denominators: arming is measured against position size
    (`notional_inr`), the trail against how far the position actually ran
    (`mfe_inr`). That is intentional.
    """
    # No high-water mark recorded (trades predating excursion tracking), or no
    # position size to measure the peak against.
    if mfe_inr is None or not notional_inr:
        return None

    # Never went green. There is no gain to protect, and a negative floor here
    # would sit above the current P&L and close every losing trade instantly.
    if mfe_inr <= 0:
        return None

    peak_pct = 100.0 * mfe_inr / notional_inr

    # Defensive clamp: keep_pct is operator-configured (TRAIL_KEEP_PCT) and a
    # fat-fingered .env value above 100 would make floor = mfe*keep_pct/100
    # exceed mfe_inr. Since pnl_now can never exceed mfe_inr (mfe_inr IS the
    # running max), pnl_now <= floor would then become true the instant tier 2
    # arms — the trail silently degrades into "exit immediately on arming"
    # instead of "give back (100-keep)% of the peak". Clamp rather than raise:
    # this runs inside a live exit path, and a bad config should degrade to a
    # sane floor, not throw.
    if keep_pct > 100 or keep_pct < 0:
        logger.warning(
            "[trail] keep_pct=%s out of [0, 100] range, clamping", keep_pct
        )
        keep_pct = max(0.0, min(100.0, keep_pct))

    floors = []
    if be_arm_pct > 0 and peak_pct >= be_arm_pct:
        floors.append(0.0)
    if arm_pct > 0 and peak_pct >= arm_pct:
        floors.append(mfe_inr * keep_pct / 100.0)

    if not floors:
        return None
    return max(floors)
