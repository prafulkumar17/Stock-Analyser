"""
PaperTradeLedger — open/close/mark-to-market business logic for pseudo-trades.

This is the pure-business-logic core. The scheduler jobs orchestrate it but
this module knows nothing about scheduling, emails, or Excel — only about
pseudo-trade lifecycle.

Key invariants:
- One PaperTrade per BrainCall (UNIQUE constraint on call_id)
- Value-capped sizing: qty = min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / price))
  whole shares; notional = qty * entry_price. A trade is skipped (returns
  None) when one share alone exceeds MAX_TRADE_VALUE_INR (qty caps to 0).
- Stop/target levels are clamped to a band off the actual fill price
  (see _clamp_levels) after orientation/repair.
- Exit prices: stop hit -> close AT stop, target hit -> close AT target,
               time expired or REVERSE -> close at current price,
               trail floor hit -> close at the live mark (like time-expiry),
               NOT at the computed floor. That asymmetry versus stop/target
               is deliberate: the floor is a trigger threshold, not a fill
               price — by the time the floor is breached the position may
               have already moved past it, and booking at the floor would
               overstate what was actually protected.
"""
import logging
import os
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.broker import paper_broker
from src.data.database import BrainCall, PaperTrade
from src.notifier.trade_guard import (
    MissingExitLevelsError,
    record_rejection,
    validate_exit_levels,
)
from src.notifier.trail import trail_floor_inr


logger = logging.getLogger(__name__)


TRADE_SIZE_INR = float(os.getenv("LEDGER_TRADE_SIZE_INR", "10000"))
STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))

# Trailing exit. Levels used to be set once at open and never revised: across
# 374 closed trades the book peaked at +1,13,239 unrealized and booked -16,854.
# closed_target kept 83% of its peak; closed_time kept 0% of +35,543 over 130
# trades. Once a position has run far enough, its floor ratchets up behind it.
#
# BE_ARM/ARM are percentages of notional; KEEP is a percentage of the peak gain.
# Simulated on the closed book at these values: equity -6,529 -> +12,253.
# Set either arm to 0 to disable that tier.
TRAIL_BE_ARM_PCT = float(os.getenv("TRAIL_BE_ARM_PCT", "0.5"))
TRAIL_ARM_PCT = float(os.getenv("TRAIL_ARM_PCT", "1.0"))
TRAIL_KEEP_PCT = float(os.getenv("TRAIL_KEEP_PCT", "60"))

# RISK_PER_TRADE_INR / MAX_NOTIONAL_INR: retained for backward compatibility
# (other modules/tests still reference them) but no longer used for equity
# sizing — value-capped sizing (MAX_TRADE_VALUE_INR / MAX_QTY below) replaced
# risk-based sizing for that purpose.
RISK_PER_TRADE_INR = float(
    os.getenv("LEDGER_RISK_PER_TRADE_INR", str(STARTING_CAPITAL_INR * 0.01))
)
MAX_NOTIONAL_INR = float(
    os.getenv("LEDGER_MAX_NOTIONAL_INR", str(STARTING_CAPITAL_INR * 0.20))
)

# Value-capped sizing (replaces risk-based sizing for equity): each equity
# trade buys min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / price)) whole shares, so
# no position exceeds MAX_TRADE_VALUE_INR of notional. Decouples size from the
# stop distance and from the arbitrary share price.
MAX_TRADE_VALUE_INR = float(os.getenv("LEDGER_MAX_TRADE_VALUE_INR", "10000"))
MAX_QTY = int(os.getenv("LEDGER_MAX_QTY", "50"))


def _value_capped_quantity(entry: float) -> int:
    """Whole shares: min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / entry)).

    Returns 0 when entry <= 0 or one share already exceeds MAX_TRADE_VALUE_INR;
    the caller (open_trade) treats 0 as "skip this trade".
    """
    if entry <= 0:
        return 0
    return min(MAX_QTY, int(MAX_TRADE_VALUE_INR // entry))

# Fallback exit-level band, derived off the ACTUAL fill price when the brain's
# own levels are missing or land on the wrong side of the fill. 1:2 risk/reward.
REPAIR_STOP_PCT = float(os.getenv("LEDGER_REPAIR_STOP_PCT", "0.03"))
REPAIR_TARGET_PCT = float(os.getenv("LEDGER_REPAIR_TARGET_PCT", "0.06"))

# Level clamp: cap how wide a stop/target may sit off the ACTUAL fill. Tighter
# brain levels pass through untouched; wider ones are pulled in. A minimum stop
# distance guards against near-zero stops that instant-close. Each side clamps
# independently, so risk:reward may drift from 1:2 — intended.
MAX_STOP_PCT = float(os.getenv("LEDGER_MAX_STOP_PCT", "0.03"))
MIN_STOP_PCT = float(os.getenv("LEDGER_MIN_STOP_PCT", "0.01"))
MAX_TARGET_PCT = float(os.getenv("LEDGER_MAX_TARGET_PCT", "0.06"))


def _is_short(direction: str) -> bool:
    """
    True for directions that profit when the price falls.

    REVERSE means "flip the prior long thesis", and `_pnl_inr` has always
    priced it with the short formula. It therefore needs short-shaped levels
    (stop ABOVE entry, target BELOW) and a short exit test — treating it as
    directionless left 77 positions running unbounded to `expires_at` with a
    stop that could never be hit.
    """
    return direction in ("SELL", "REVERSE")


def _is_directional(direction: str) -> bool:
    """True for any direction carrying a price-based exit plan."""
    return direction == "BUY" or _is_short(direction)


def _clamp_levels(
    direction: str, fill: Optional[float],
    stop_loss: Optional[float], target_price: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """Clamp stop/target distance off `fill` for directional trades.

    Stop distance is bounded to [MIN_STOP_PCT, MAX_STOP_PCT]; target distance is
    capped at MAX_TARGET_PCT. Levels are re-derived on the correct side of the
    fill for the direction — long above/below the fill, short mirrored.
    """
    if not _is_directional(direction) or fill is None or fill <= 0:
        return stop_loss, target_price
    if stop_loss is not None:
        dist = max(MIN_STOP_PCT, min(abs(fill - stop_loss) / fill, MAX_STOP_PCT))
        stop_loss = round(
            fill * (1 - dist) if direction == "BUY" else fill * (1 + dist), 2)
    if target_price is not None:
        dist = min(abs(target_price - fill) / fill, MAX_TARGET_PCT)
        target_price = round(
            fill * (1 + dist) if direction == "BUY" else fill * (1 - dist), 2)
    return stop_loss, target_price


def _orient_levels_by_direction(
    direction: str, entry: float,
    stop_loss: Optional[float], target_price: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """
    Defensive: brain frequently emits absolute technical levels (resistance,
    support) without flipping them by trade direction. For a SELL signal the
    brain often labels the *resistance* level as ``target_price`` (above entry)
    and the *support* level as ``stop_loss`` (below entry) — which is exactly
    backwards for a short, and causes ``evaluate_exit`` to mechanically
    "target-close" every short at a loss.

    Rule:
      BUY           expects stop_loss <= entry <= target_price
      SELL/REVERSE  expects target_price <= entry <= stop_loss
    If both levels are present AND clearly inverted, swap them. Other
    arrangements (one missing, both on the same side of entry, etc.) are
    left alone — those are ambiguous and the brain may have intended them.
    """
    if stop_loss is None or target_price is None or entry is None:
        return stop_loss, target_price
    if direction == "BUY" and target_price < entry < stop_loss:
        return target_price, stop_loss   # swapped
    if _is_short(direction) and stop_loss < entry < target_price:
        return target_price, stop_loss   # swapped
    return stop_loss, target_price


def _ensure_oriented_levels(
    direction: str, fill: Optional[float],
    stop_loss: Optional[float], target_price: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """
    Guarantee a directional trade has a stop AND target on the correct side of
    the *actual fill* price, repairing — never dropping — what the brain got
    wrong.

    BUY wants stop < fill < target.  SELL/REVERSE want target < fill < stop.

    The swap above only fixes cleanly-inverted pairs. It cannot fix the two
    real-world failures we see: (1) collapsed levels where entry==stop==target,
    and (2) levels computed off a stale price that drift to the wrong side of
    the price the trade actually opens at. Either leaves a level on the wrong
    side of the fill, which `evaluate_exit` "target-closes" instantly at a loss.

    Any missing or wrong-side level (including one equal to the fill, which is a
    zero-distance instant close) is re-derived from a percentage band off the
    fill. A level the brain already placed correctly is preserved.

    Directions with no price-based exit plan are left untouched and fall
    through to `validate_exit_levels`.
    """
    if not _is_directional(direction) or fill is None or fill <= 0:
        return stop_loss, target_price
    if direction == "BUY":
        if stop_loss is None or stop_loss >= fill:
            stop_loss = round(fill * (1.0 - REPAIR_STOP_PCT), 2)
        if target_price is None or target_price <= fill:
            target_price = round(fill * (1.0 + REPAIR_TARGET_PCT), 2)
    else:  # SELL / REVERSE — short
        if stop_loss is None or stop_loss <= fill:
            stop_loss = round(fill * (1.0 + REPAIR_STOP_PCT), 2)
        if target_price is None or target_price >= fill:
            target_price = round(fill * (1.0 - REPAIR_TARGET_PCT), 2)
    return stop_loss, target_price


class PaperTradeLedger:
    """Open/close/mark pseudo-trades against a SQLAlchemy session."""

    def __init__(self, db: Session):
        self.db = db

    # ---------- Open ----------

    def open_trade(self, call: BrainCall, current_price: float) -> Optional[PaperTrade]:
        """
        Create a paper-trade for the given call, sized via value-capped sizing:
        qty = min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / current_price)) whole
        shares, notional = qty * current_price. Stop/target levels are
        oriented, repaired, and clamped off the actual fill before the trade
        is recorded.
        Idempotent on call_id — returns existing trade if already opened.

        Returns None (recording a rejection) if the call is missing
        stop_loss/target_price, or if one share alone exceeds
        MAX_TRADE_VALUE_INR (quantity caps to 0, so the trade is skipped).
        """
        existing = (self.db.query(PaperTrade)
                       .filter_by(call_id=call.call_id).first())
        if existing is not None:
            return existing

        expires_at = (datetime.utcnow()
                      + timedelta(days=call.time_horizon_days or 5))
        stop_loss, target_price = _orient_levels_by_direction(
            call.direction, current_price, call.stop_loss, call.target_price,
        )
        # Repair missing/wrong-side BUY/SELL levels off the actual fill so every
        # trade opens with an oriented exit plan (preserving correct levels).
        stop_loss, target_price = _ensure_oriented_levels(
            call.direction, current_price, stop_loss, target_price,
        )
        # Clamp exit levels to a tight band off the fill (keeps tighter levels).
        stop_loss, target_price = _clamp_levels(
            call.direction, current_price, stop_loss, target_price,
        )
        # Value-capped sizing: fixed ₹ ceiling per trade, whole shares.
        quantity = _value_capped_quantity(current_price)
        if quantity <= 0:
            logger.info(
                "[ledger] skip %s — 1 share > max trade value (price=%.2f)",
                call.ticker, current_price,
            )
            record_rejection(
                asset_class=call.asset_class or "equity",
                ticker=call.ticker,
                reason=f"1 share exceeds max trade value (price={current_price:.2f})",
                context={
                    "call_id": call.call_id,
                    "direction": call.direction,
                    "generated_by": call.generated_by,
                    "price": current_price,
                },
            )
            return None
        notional = quantity * current_price
        try:
            validate_exit_levels(stop_loss, target_price)
        except MissingExitLevelsError as e:
            logger.warning(
                "[trade_guard] rejecting %s/%s — %s",
                call.ticker, call.call_id, e,
            )
            record_rejection(
                asset_class=call.asset_class or "equity",
                ticker=call.ticker,
                reason=str(e),
                context={
                    "call_id": call.call_id,
                    "direction": call.direction,
                    "generated_by": call.generated_by,
                    "stop_loss": stop_loss,
                    "target_price": target_price,
                },
            )
            return None
        trade = PaperTrade(
            trade_id=uuid4().hex,
            call_id=call.call_id,
            ticker=call.ticker,
            direction=call.direction,
            sector=call.sector,
            tier=call.tier_depth,
            conflict_bucket=call.tier_conflict,
            generated_by=call.generated_by,
            notional_inr=notional,
            entry_price=current_price,
            quantity=quantity,
            stop_loss=stop_loss,
            target_price=target_price,
            time_horizon_days=call.time_horizon_days,
            expires_at=expires_at,
            opened_at=datetime.utcnow(),
            status="open",
            current_price=current_price,
            unrealized_pnl_inr=0.0,
        )
        self.db.add(trade)
        self.db.commit()
        paper_broker.mirror_open(trade)
        return trade

    # ---------- Exit evaluation ----------

    def evaluate_exit(self, trade: PaperTrade, current_price: float) -> bool:
        """
        Evaluate exit triggers for an open trade. Returns True if closed.

        Trigger order: target hit -> stop hit -> trail -> time expired.
        Updates MTM if no trigger fires.
        """
        if trade.status != "open":
            return False

        # Track excursion on every observed price (before exit checks) so MFE/MAE
        # includes the tick that triggers the exit.
        self._update_excursion(trade, current_price)

        # 1. Target hit (close AT target — optimistic execution per spec)
        if trade.target_price is not None:
            if (trade.direction == "BUY" and current_price >= trade.target_price) or \
               (_is_short(trade.direction) and current_price <= trade.target_price):
                self._close(trade, exit_price=trade.target_price,
                            reason="closed_target")
                paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
                return True

        # 2. Stop hit
        if trade.stop_loss is not None:
            if (trade.direction == "BUY" and current_price <= trade.stop_loss) or \
               (_is_short(trade.direction) and current_price >= trade.stop_loss):
                self._close(trade, exit_price=trade.stop_loss, reason="closed_stop")
                paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
                return True

        # 3. Trailing exit — the position has given back too much of its peak.
        #    Books at the live mark, not the computed floor: deliberately more
        #    conservative than target/stop, which book at the level.
        floor = trail_floor_inr(
            trade.mfe_inr, trade.notional_inr,
            TRAIL_BE_ARM_PCT, TRAIL_ARM_PCT, TRAIL_KEEP_PCT,
        )
        if floor is not None:
            pnl_now = self._pnl_inr(trade.direction, trade.entry_price,
                                    current_price, trade.quantity)
            if pnl_now <= floor:
                self._close(trade, exit_price=current_price,
                            reason="closed_trail")
                paper_broker.mirror_close(
                    trade, exit_reason=trade.exit_reason or "exit")
                return True

        # 4. Time expired
        if trade.expires_at is not None and datetime.utcnow() >= trade.expires_at:
            self._close(trade, exit_price=current_price, reason="closed_time")
            paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
            return True

        # No exit — just MTM
        self._mark(trade, current_price)
        return False

    def close_for_reverse(self, trade: PaperTrade, current_price: float) -> None:
        """Close a trade because the brain emitted a REVERSE call on its asset."""
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price, reason="closed_reverse")
        paper_broker.mirror_close(trade, exit_reason="reverse")

    def close_for_model_reset(self, trade: PaperTrade, current_price: float) -> None:
        """Flatten a trade for a one-time sizing-model reset.

        Uses status/reason "closed_model_reset", which is intentionally NOT in
        performance_report.CLOSED_STATUSES, so these closes are excluded from the
        strategy scorecard.
        """
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price, reason="closed_model_reset")
        paper_broker.mirror_close(trade, exit_reason="model_reset")

    def close_for_level_bugfix(self, trade: PaperTrade, current_price: float) -> None:
        """Flatten a position whose stored levels are oriented for the wrong side.

        REVERSE trades opened before `evaluate_exit` handled shorts carry a stop
        BELOW entry. Under the fixed exit test `current_price >= stop_loss` is
        true straight away, which would close them AT that stop — booking a
        fabricated profit on a short. Closing at the live price instead books
        what the position is actually worth.

        Uses status/reason "closed_reverse_bugfix", intentionally NOT in
        performance_report.CLOSED_STATUSES: a bug cleanup says nothing about the
        strategy (same rationale as close_for_model_reset).
        """
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price,
                    reason="closed_reverse_bugfix")
        paper_broker.mirror_close(trade, exit_reason="reverse_bugfix")

    def close_for_thesis_exit(self, trade: PaperTrade, current_price: float) -> None:
        """Close a trade because position_analyser returned EXIT."""
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price, reason="closed_thesis_exit")
        paper_broker.mirror_close(trade, exit_reason="thesis_exit")

    # ---------- Internal ----------

    def _pnl_inr(self, direction: str, entry: float, exit_p: float, qty: float) -> float:
        """P&L in INR. BUY profit when exit > entry; SELL profit when exit < entry."""
        if direction == "BUY":
            return (exit_p - entry) * qty
        return (entry - exit_p) * qty  # SELL or REVERSE

    def _update_excursion(self, trade: PaperTrade, current_price: float) -> None:
        """Update max favorable / adverse excursion from the current price."""
        pnl = self._pnl_inr(trade.direction, trade.entry_price,
                            current_price, trade.quantity)
        if trade.mfe_inr is None or pnl > trade.mfe_inr:
            trade.mfe_inr = pnl
        if trade.mae_inr is None or pnl < trade.mae_inr:
            trade.mae_inr = pnl

    def _close(self, trade: PaperTrade, exit_price: float, reason: str) -> None:
        pnl = self._pnl_inr(trade.direction, trade.entry_price, exit_price,
                            trade.quantity)
        trade.status = reason
        trade.exit_reason = reason
        trade.exit_price = exit_price
        trade.closed_at = datetime.utcnow()
        trade.realized_pnl_inr = pnl
        trade.realized_pnl_pct = pnl / trade.notional_inr if trade.notional_inr else 0.0
        trade.current_price = exit_price
        trade.unrealized_pnl_inr = None
        self.db.commit()

    def _mark(self, trade: PaperTrade, current_price: float) -> None:
        pnl = self._pnl_inr(trade.direction, trade.entry_price, current_price,
                            trade.quantity)
        trade.current_price = current_price
        trade.unrealized_pnl_inr = pnl
        trade.last_marked_at = datetime.utcnow()
        self.db.commit()
