"""
Option-specific ledger helpers.

`open_option_trade(db, call, premium, lot_size, lots, straddle_id)` — creates
a PaperTrade for an option position. Idempotent on call_id.

`evaluate_exit_option(db, trade, current_premium)` — evaluates exit triggers
(target/stop/expiry-day-minus-1) and closes the position if any fires.
Returns True if closed, False otherwise.
"""
import logging
import os
from datetime import datetime, date, timedelta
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
from src.options.chain_fetcher import OptionSnapshot


logger = logging.getLogger(__name__)


OPTION_STOP_RATIO = 0.5      # Exit when premium drops to 50% of entry
OPTION_TARGET_RATIO = 2.0    # Exit when premium doubles

# Theta-burn exit. Long options decay every day they are held, and the
# delta-leverage stop sits ~40% away — so a position can be hollowed out by
# decay without ever touching stop or target. We exit when one day of decay is
# too large a share of what is left:
#
#     |theta| / current_premium >= THETA_EXIT_PCT
#
# theta/premium is small early (a 6-DTE ATM NIFTY weekly is ~8%/day) and rises
# sharply into expiry as the premium collapses, so 0.15 exits roughly 3-4 days
# out rather than riding the terminal decay cliff. It also catches a position
# whose premium has already caved in. Set OPTION_THETA_EXIT_PCT=0 to disable.
THETA_EXIT_PCT = float(os.getenv("OPTION_THETA_EXIT_PCT", "0.15"))


def options_enabled() -> bool:
    """
    Master switch for opening option positions. Default OFF.

    Buying naked options was the single largest source of paper losses (a 0.5x
    stop books a 50% loss on any adverse move, and option notional dwarfs
    equity), so option opening is disabled unless ENABLE_OPTION_TRADES=1.
    All option opens funnel through open_option_trade, so gating it here is
    authoritative regardless of what gets proposed.
    """
    return os.getenv("ENABLE_OPTION_TRADES", "0") == "1"

# Lots per option emission. Default 1 preserves existing test expectations;
# bump via .env (OPTION_LOTS_PER_TRADE=2) to scale option notional uniformly
# across all 4 option emitters (translation, proactive, commodity_emit,
# commodity_proactive). The opener's `lots` parameter still overrides at
# the call site if needed.
OPTION_LOTS_PER_TRADE = int(os.getenv("OPTION_LOTS_PER_TRADE", "1"))


def open_option_trade(
    db: Session,
    call: BrainCall,
    premium: float,
    lot_size: int,
    lots: int = 1,
    straddle_id: Optional[str] = None,
    snapshot: Optional[OptionSnapshot] = None,
) -> Optional[PaperTrade]:
    """
    Create a paper-trade for an option position. Idempotent on call_id.
    Quantity = lot_size × lots; notional = premium × quantity.

    Returns None if the call is missing stop_loss or target_price; the
    rejection is buffered for the per-job summary email.

    `snapshot` captures Greeks/IV/OI/spot at entry. Optional so legacy tests
    that don't have access to a live chain still work; production callers
    should always pass one so post-hoc decision audits have the full context.
    """
    existing = db.query(PaperTrade).filter_by(call_id=call.call_id).first()
    if existing is not None:
        return existing

    if not options_enabled():
        logger.info(
            "[options] ENABLE_OPTION_TRADES!=1 — refusing to open option %s/%s",
            call.ticker, call.call_id,
        )
        return None

    try:
        validate_exit_levels(call.stop_loss, call.target_price)
    except MissingExitLevelsError as e:
        logger.warning(
            "[trade_guard] rejecting option %s/%s — %s",
            call.ticker, call.call_id, e,
        )
        record_rejection(
            asset_class="option",
            ticker=call.ticker,
            reason=str(e),
            context={
                "call_id": call.call_id,
                "underlying": call.option_underlying,
                "strike": call.option_strike,
                "option_type": call.option_type,
                "generated_by": call.generated_by,
                "premium": premium,
            },
        )
        return None

    quantity = lot_size * lots
    notional = premium * quantity

    # expires_at for time-based exit checks: 1 day before option expiry
    if call.option_expiry is not None:
        expires_at = datetime.combine(
            call.option_expiry - timedelta(days=1), datetime.min.time()
        )
    else:
        expires_at = datetime.utcnow() + timedelta(days=30)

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
        entry_price=premium,
        quantity=float(quantity),
        stop_loss=call.stop_loss,
        target_price=call.target_price,
        time_horizon_days=call.time_horizon_days,
        expires_at=expires_at,
        opened_at=datetime.utcnow(),
        status="open",
        current_price=premium,
        unrealized_pnl_inr=0.0,
        # Phase 4a / 4b fields
        asset_class="option",
        option_underlying=call.option_underlying,
        option_type=call.option_type,
        option_strike=call.option_strike,
        option_expiry=call.option_expiry,
        option_lot_size=lot_size,
        option_lots=lots,
        straddle_id=straddle_id,
    )
    if snapshot is not None:
        trade.entry_iv = snapshot.iv
        trade.entry_delta = snapshot.delta
        trade.entry_gamma = snapshot.gamma
        trade.entry_theta = snapshot.theta
        trade.entry_vega = snapshot.vega
        trade.entry_oi = snapshot.oi
        trade.entry_volume = snapshot.volume
        trade.entry_bid = snapshot.bid
        trade.entry_ask = snapshot.ask
        trade.entry_underlying_spot = snapshot.underlying_spot
        # Seed current_* with entry values so first ledger render has signal
        trade.current_iv = snapshot.iv
        trade.current_delta = snapshot.delta
        trade.current_theta = snapshot.theta
        trade.current_underlying_spot = snapshot.underlying_spot
    db.add(trade)
    db.commit()
    return trade


def evaluate_exit_option(
    db: Session, trade: PaperTrade, current_premium: float,
) -> bool:
    """
    Evaluate exit triggers for an open option trade.

    Trigger order: target → stop → expiry-day-minus-1.
    Closes the trade if any trigger fires; otherwise marks unrealized P&L.
    Returns True if closed.
    """
    if trade.status != "open":
        return False

    # Record how far this trade ran in each direction before it resolved.
    # Mirrors ledger._update_excursion on the equity side; without it every
    # option closes with mfe/mae NULL and the stop/target multipliers can
    # never be calibrated against what actually happened.
    _update_excursion(trade, current_premium)

    entry = trade.entry_price
    # Prefer the stored expected-exit levels (Greek-aware, set at open by
    # compute_option_levels). Fall back to the flat ratio band only when a
    # level is missing — mirrors the equity path in ledger.evaluate_exit.
    target_price = (trade.target_price
                    if trade.target_price is not None
                    else entry * OPTION_TARGET_RATIO)
    stop_price = (trade.stop_loss
                  if trade.stop_loss is not None
                  else entry * OPTION_STOP_RATIO)

    # 1. Target hit (premium has at least doubled)
    if current_premium >= target_price:
        _close(trade, exit_price=target_price, reason="closed_target")
        db.commit()
        paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
        return True

    # 2. Stop hit (premium has dropped to 50% or less)
    if current_premium <= stop_price:
        _close(trade, exit_price=stop_price, reason="closed_stop")
        db.commit()
        paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
        return True

    # 3. Theta burn — decay is eating too much of what's left to recover from
    if THETA_EXIT_PCT > 0 and trade.current_theta and current_premium > 0:
        if abs(trade.current_theta) / current_premium >= THETA_EXIT_PCT:
            _close(trade, exit_price=current_premium, reason="closed_theta")
            db.commit()
            paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
            return True

    # 4. Expiry-day-minus-1 forced close
    if trade.option_expiry is not None:
        force_close_date = trade.option_expiry - timedelta(days=1)
        if date.today() >= force_close_date:
            _close(trade, exit_price=current_premium, reason="closed_time")
            db.commit()
            paper_broker.mirror_close(trade, exit_reason=trade.exit_reason or "exit")
            return True

    # No exit — just MTM
    _mark(trade, current_premium)
    db.commit()
    return False


def close_option_manually(
    db: Session, trade: PaperTrade, exit_premium: float,
) -> bool:
    """
    Discretionary close of an open option position at `exit_premium`.

    Uses status/reason "closed_manual", which is intentionally NOT in
    performance_report.CLOSED_STATUSES — a hand-picked exit says nothing about
    the strategy, so it stays out of the scorecard (same rationale as
    ledger.close_for_model_reset). Realised P&L is still booked on the trade.

    Returns True if this call closed the trade, False if it was already closed.
    """
    if trade.status != "open":
        return False
    _close(trade, exit_price=exit_premium, reason="closed_manual")
    db.commit()
    paper_broker.mirror_close(trade, exit_reason="closed_manual")
    return True


def _close(trade: PaperTrade, exit_price: float, reason: str) -> None:
    """Mutate trade to closed state. Caller commits."""
    pnl = (exit_price - trade.entry_price) * trade.quantity
    trade.status = reason
    trade.exit_reason = reason
    trade.exit_price = exit_price
    trade.closed_at = datetime.utcnow()
    trade.realized_pnl_inr = pnl
    trade.realized_pnl_pct = (pnl / trade.notional_inr
                               if trade.notional_inr else 0.0)
    trade.current_price = exit_price
    trade.unrealized_pnl_inr = None


def _update_excursion(trade: PaperTrade, current_premium: float) -> None:
    """Track max favourable / adverse excursion. Options are always bought
    (direction is BUY in v1), so P&L is simply premium gain x quantity."""
    pnl = (current_premium - trade.entry_price) * trade.quantity
    if trade.mfe_inr is None or pnl > trade.mfe_inr:
        trade.mfe_inr = pnl
    if trade.mae_inr is None or pnl < trade.mae_inr:
        trade.mae_inr = pnl


def _mark(trade: PaperTrade, current_premium: float) -> None:
    """Update MTM state. Caller commits."""
    pnl = (current_premium - trade.entry_price) * trade.quantity
    trade.current_price = current_premium
    trade.unrealized_pnl_inr = pnl
    trade.last_marked_at = datetime.utcnow()
