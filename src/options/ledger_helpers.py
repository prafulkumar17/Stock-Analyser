"""
Option-specific ledger helpers.

`open_option_trade(db, call, premium, lot_size, lots, straddle_id)` — creates
a PaperTrade for an option position. Idempotent on call_id.

`evaluate_exit_option(db, trade, current_premium)` — evaluates exit triggers
(target/stop/expiry-day-minus-1) and closes the position if any fires.
Returns True if closed, False otherwise.
"""
from datetime import datetime, date, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.broker import paper_broker
from src.data.database import BrainCall, PaperTrade
from src.options.chain_fetcher import OptionSnapshot


OPTION_STOP_RATIO = 0.5      # Exit when premium drops to 50% of entry
OPTION_TARGET_RATIO = 2.0    # Exit when premium doubles


def open_option_trade(
    db: Session,
    call: BrainCall,
    premium: float,
    lot_size: int,
    lots: int = 1,
    straddle_id: Optional[str] = None,
    snapshot: Optional[OptionSnapshot] = None,
) -> PaperTrade:
    """
    Create a paper-trade for an option position. Idempotent on call_id.
    Quantity = lot_size × lots; notional = premium × quantity.

    `snapshot` captures Greeks/IV/OI/spot at entry. Optional so legacy tests
    that don't have access to a live chain still work; production callers
    should always pass one so post-hoc decision audits have the full context.
    """
    existing = db.query(PaperTrade).filter_by(call_id=call.call_id).first()
    if existing is not None:
        return existing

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
        stop_loss=None,        # option exits use ratio-based, not absolute
        target_price=None,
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

    entry = trade.entry_price
    target_price = entry * OPTION_TARGET_RATIO
    stop_price = entry * OPTION_STOP_RATIO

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

    # 3. Expiry-day-minus-1 forced close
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


def _mark(trade: PaperTrade, current_premium: float) -> None:
    """Update MTM state. Caller commits."""
    pnl = (current_premium - trade.entry_price) * trade.quantity
    trade.current_price = current_premium
    trade.unrealized_pnl_inr = pnl
    trade.last_marked_at = datetime.utcnow()
