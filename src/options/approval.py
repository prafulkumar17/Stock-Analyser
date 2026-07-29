"""Approve/reject a TradeProposal: enforce the global cap, open at a fresh price."""
import logging
import os
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from src.broker import paper_broker
from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.notifier.ledger import (
    PaperTradeLedger, STARTING_CAPITAL_INR, MAX_TRADE_VALUE_INR,
)
from src.notifier.price_fetcher import get_close_price  # equity/commodity spot
from src.options.chain_fetcher import get_option_snapshot
from src.options.ledger_helpers import open_option_trade
from src.options.atr import atr_pct_for_underlying
from src.options.levels import (
    compute_option_levels, validate_option_leg,
)

logger = logging.getLogger(__name__)

# Exposure is governed by CAPITAL (the cash gate) plus a daily new-trade
# throttle — not an arbitrary concurrent-trade count. MAX_OPEN_TRADES stays only
# as a high safety ceiling; the cash gate is the real limit on total exposure.
MAX_OPEN_TRADES = int(os.getenv("MAX_OPEN_TRADES", "100"))
MAX_NEW_TRADES_PER_DAY = int(os.getenv("MAX_NEW_TRADES_PER_DAY", "10"))
CAPITAL_INR = STARTING_CAPITAL_INR


@dataclass
class ApprovalResult:
    ok: bool
    reason: str
    trade_id: str | None = None


def open_slots_available(db: Session) -> int:
    n_open = db.query(PaperTrade).filter_by(status="open").count()
    return MAX_OPEN_TRADES - n_open


def invested_inr(db: Session) -> float:
    """Total notional currently deployed across all open trades."""
    total = 0.0
    for t in db.query(PaperTrade).filter_by(status="open").all():
        n = t.notional_inr
        if n is None:
            try:
                n = (t.quantity or 0) * float(t.entry_price or 0)
            except (TypeError, ValueError):
                n = 0.0
        total += n or 0.0
    return total


def opened_today(db: Session, now: datetime | None = None) -> int:
    """Number of trades opened since the start of the current UTC day."""
    now = now or datetime.utcnow()
    start = datetime(now.year, now.month, now.day)
    return db.query(PaperTrade).filter(PaperTrade.opened_at >= start).count()


def _open_equity(db: Session, call: BrainCall) -> PaperTrade | None:
    price = get_close_price(call.ticker)
    if price is None or price <= 0:
        return None
    return PaperTradeLedger(db).open_trade(call, current_price=price)


def _open_option(db: Session, call: BrainCall) -> PaperTrade | None:
    snap = get_option_snapshot(call.option_underlying, call.option_strike,
                               call.option_expiry, call.option_type)
    # Re-validate at approval time: the proposal may have been sitting in the
    # queue while the strike went illiquid or the quote went stale.
    reason = validate_option_leg(
        snap, strike=call.option_strike, option_type=call.option_type,
        expiry=call.option_expiry,
    )
    if reason is not None:
        logger.info(
            "[approval] refusing to open %s %s %s — %s",
            call.option_underlying, call.option_strike, call.option_type, reason,
        )
        return None
    # Recompute Greek-aware levels off the FRESH premium so the stored
    # expected-exit price matches the actual fill.
    atr_pct = atr_pct_for_underlying(call.option_underlying)
    levels = compute_option_levels(
        snap.premium, snap.delta, atr_pct, snap.underlying_spot,
    )
    if levels is None:
        logger.info(
            "[approval] no Greek-based levels for %s %s %s; not opening",
            call.option_underlying, call.option_strike, call.option_type,
        )
        return None
    call.stop_loss, call.target_price = levels
    db.commit()
    trade = open_option_trade(
        db, call, premium=snap.premium,
        lot_size=call.option_lot_size or 1, lots=call.option_lots or 1,
        straddle_id=call.straddle_id, snapshot=snap,
    )
    if trade is None:
        return None
    paper_broker.mirror_open(trade)
    return trade


def approve_proposal(db: Session, proposal_id: str) -> ApprovalResult:
    p = db.query(TradeProposal).filter_by(proposal_id=proposal_id).first()
    if p is None:
        return ApprovalResult(False, "proposal not found")
    if p.status != "pending":
        return ApprovalResult(False, f"proposal is {p.status}")
    # Optional daily new-trade throttle (churn limit). A value <= 0 disables it,
    # leaving CAPITAL (the cash gate below) as the only limit on how much trades.
    if MAX_NEW_TRADES_PER_DAY > 0 and opened_today(db) >= MAX_NEW_TRADES_PER_DAY:
        return ApprovalResult(
            False, f"daily new-trade cap reached ({MAX_NEW_TRADES_PER_DAY})")
    # Portfolio cash gate — never deploy more than capital. Reserve one
    # max-trade-value slot so the incoming trade can't push total past capital.
    if invested_inr(db) + MAX_TRADE_VALUE_INR > CAPITAL_INR:
        return ApprovalResult(False, "capital fully deployed (cash cap)")
    # High safety ceiling on concurrent trades (cash gate is the real limit).
    if open_slots_available(db) <= 0:
        return ApprovalResult(False, f"open-trade cap reached ({MAX_OPEN_TRADES})")

    call = db.query(BrainCall).filter_by(call_id=p.call_id).first()
    if call is None:
        return ApprovalResult(False, "originating call missing")

    trade = _open_option(db, call) if p.asset_class == "option" else _open_equity(db, call)
    if trade is None:
        return ApprovalResult(False, "could not price/open instrument")

    p.status = "approved"
    p.decided_at = datetime.utcnow()
    p.resulting_trade_id = trade.trade_id
    db.commit()
    return ApprovalResult(True, "opened", trade.trade_id)


def reject_proposal(db: Session, proposal_id: str) -> bool:
    p = db.query(TradeProposal).filter_by(proposal_id=proposal_id, status="pending").first()
    if p is None:
        return False
    p.status = "rejected"
    p.decided_at = datetime.utcnow()
    db.commit()
    return True
