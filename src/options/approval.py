"""Approve/reject a TradeProposal: enforce the global cap, open at a fresh price."""
import logging
import os
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from src.broker import paper_broker
from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.notifier.ledger import PaperTradeLedger
from src.notifier.price_fetcher import get_close_price  # equity/commodity spot
from src.options.chain_fetcher import get_option_snapshot
from src.options.ledger_helpers import open_option_trade
from src.options.levels import compute_option_levels, default_atr_pct_for_underlying

logger = logging.getLogger(__name__)
MAX_OPEN_TRADES = int(os.getenv("MAX_OPEN_TRADES", "10"))


@dataclass
class ApprovalResult:
    ok: bool
    reason: str
    trade_id: str | None = None


def open_slots_available(db: Session) -> int:
    n_open = db.query(PaperTrade).filter_by(status="open").count()
    return MAX_OPEN_TRADES - n_open


def _open_equity(db: Session, call: BrainCall) -> PaperTrade | None:
    price = get_close_price(call.ticker)
    if price is None or price <= 0:
        return None
    return PaperTradeLedger(db).open_trade(call, current_price=price)


def _open_option(db: Session, call: BrainCall) -> PaperTrade | None:
    snap = get_option_snapshot(call.option_underlying, call.option_strike,
                               call.option_expiry, call.option_type)
    if snap is None or snap.premium is None or snap.premium <= 0:
        return None
    # Recompute Greek-aware levels off the FRESH premium so the stored
    # expected-exit price matches the actual fill.
    atr_pct = default_atr_pct_for_underlying(call.option_underlying)
    stop, target = compute_option_levels(snap.premium, snap.delta, atr_pct)
    call.stop_loss, call.target_price = stop, target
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
