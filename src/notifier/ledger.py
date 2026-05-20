"""
PaperTradeLedger — open/close/mark-to-market business logic for pseudo-trades.

This is the pure-business-logic core. The scheduler jobs orchestrate it but
this module knows nothing about scheduling, emails, or Excel — only about
pseudo-trade lifecycle.

Key invariants:
- One PaperTrade per BrainCall (UNIQUE constraint on call_id)
- Fixed sizing: TRADE_SIZE_INR per trade (₹10K)
- Quantity = notional / entry_price (fractional shares allowed in paper trading)
- Exit prices: stop hit -> close AT stop, target hit -> close AT target,
               time expired or REVERSE -> close at current price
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


logger = logging.getLogger(__name__)


TRADE_SIZE_INR = float(os.getenv("LEDGER_TRADE_SIZE_INR", "10000"))
STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))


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
      BUY  expects stop_loss <= entry <= target_price
      SELL expects target_price <= entry <= stop_loss
    If both levels are present AND clearly inverted, swap them. Other
    arrangements (one missing, both on the same side of entry, etc.) are
    left alone — those are ambiguous and the brain may have intended them.
    """
    if stop_loss is None or target_price is None or entry is None:
        return stop_loss, target_price
    if direction == "BUY" and target_price < entry < stop_loss:
        return target_price, stop_loss   # swapped
    if direction == "SELL" and stop_loss < entry < target_price:
        return target_price, stop_loss   # swapped
    return stop_loss, target_price


def _levels_oriented(
    direction: str, entry: Optional[float],
    stop_loss: Optional[float], target_price: Optional[float],
) -> bool:
    """
    True if stop/target sit on the correct side of the *actual fill* price.

    BUY  → stop < entry < target.   SELL → target < entry < stop.

    The swap above only fixes cleanly-inverted pairs. It cannot fix the two
    real-world failures we see: (1) collapsed levels where entry==stop==target,
    and (2) levels computed off a stale price that drift to the wrong side of
    the price the trade actually opens at. Both produce a target on the wrong
    side of the fill, which `evaluate_exit` "target-closes" instantly at a loss.
    A target equal to entry is also rejected (zero-distance → instant close).

    Non-BUY/SELL directions (e.g. REVERSE) never auto-exit on price, so they
    pass through unchecked.
    """
    if direction not in ("BUY", "SELL"):
        return True
    if entry is None or stop_loss is None or target_price is None:
        return True  # missing-level case is handled by validate_exit_levels
    if direction == "BUY":
        return stop_loss < entry < target_price
    return target_price < entry < stop_loss  # SELL


class PaperTradeLedger:
    """Open/close/mark pseudo-trades against a SQLAlchemy session."""

    def __init__(self, db: Session):
        self.db = db

    # ---------- Open ----------

    def open_trade(self, call: BrainCall, current_price: float) -> Optional[PaperTrade]:
        """
        Create a paper-trade for the given call, sized at TRADE_SIZE_INR.
        Idempotent on call_id — returns existing trade if already opened.

        Returns None if the call is missing stop_loss or target_price; the
        rejection is buffered for the per-job summary email.
        """
        existing = (self.db.query(PaperTrade)
                       .filter_by(call_id=call.call_id).first())
        if existing is not None:
            return existing

        quantity = TRADE_SIZE_INR / current_price if current_price > 0 else 0.0
        expires_at = (datetime.utcnow()
                      + timedelta(days=call.time_horizon_days or 5))
        stop_loss, target_price = _orient_levels_by_direction(
            call.direction, current_price, call.stop_loss, call.target_price,
        )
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

        # Reject any BUY/SELL whose target isn't on the correct side of the
        # *actual fill* price — those "hit target" instantly and book a
        # guaranteed loss (the AUTOAXLES/HATSUN/GOLDETF pattern).
        if not _levels_oriented(call.direction, current_price, stop_loss, target_price):
            reason = (f"levels not oriented for {call.direction} around fill "
                      f"{current_price} (stop={stop_loss}, target={target_price})")
            logger.warning("[trade_guard] rejecting %s/%s — %s",
                           call.ticker, call.call_id, reason)
            record_rejection(
                asset_class=call.asset_class or "equity",
                ticker=call.ticker,
                reason=reason,
                context={
                    "call_id": call.call_id,
                    "direction": call.direction,
                    "generated_by": call.generated_by,
                    "entry": current_price,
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
            notional_inr=TRADE_SIZE_INR,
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

        Trigger order: target hit -> stop hit -> time expired.
        Updates MTM if no trigger fires.
        """
        if trade.status != "open":
            return False

        # 1. Target hit (close AT target — optimistic execution per spec)
        if trade.target_price is not None:
            if (trade.direction == "BUY" and current_price >= trade.target_price) or \
               (trade.direction == "SELL" and current_price <= trade.target_price):
                self._close(trade, exit_price=trade.target_price,
                            reason="closed_target")
                paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
                return True

        # 2. Stop hit
        if trade.stop_loss is not None:
            if (trade.direction == "BUY" and current_price <= trade.stop_loss) or \
               (trade.direction == "SELL" and current_price >= trade.stop_loss):
                self._close(trade, exit_price=trade.stop_loss, reason="closed_stop")
                paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
                return True

        # 3. Time expired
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
