"""TradeProposal lifecycle: create (idempotent), list-with-lazy-expire, bulk expire."""
import logging
from datetime import datetime, time
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from src.data.database import BrainCall, TradeProposal

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
_NSE_CLOSE = time(15, 30)
_MCX_CLOSE = time(23, 30)
# Commodity-option underlyings that trade the MCX evening session but whose
# symbol does NOT start with "MCX". Used only as a fallback when the emitter
# doesn't pass an explicit segment.
_MCX_MARKERS = ("MCX", "GOLD", "CRUDE", "SILVER", "COPPER", "NATGAS", "NATURALGAS")


def _infer_segment(symbol: str) -> str:
    s = (symbol or "").upper()
    return "MCX" if any(m in s for m in _MCX_MARKERS) else "NSE"


def session_close_expiry(segment: str, now: datetime | None = None) -> datetime:
    """segment == "MCX" -> 23:30 IST close; anything else -> 15:30 IST (NSE)."""
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    close_t = _MCX_CLOSE if segment.upper() == "MCX" else _NSE_CLOSE
    close_ist = now.replace(hour=close_t.hour, minute=close_t.minute,
                            second=0, microsecond=0)
    # Store as naive UTC (matches the rest of the schema's utcnow() usage).
    return close_ist.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def create_proposal(db: Session, call: BrainCall, proposed_entry_price: float,
                    instrument_summary: str | None = None,
                    segment: str | None = None) -> TradeProposal | None:
    existing = db.query(TradeProposal).filter_by(call_id=call.call_id).first()
    if existing is not None:
        return existing
    if segment is None:
        segment = _infer_segment(call.option_underlying or call.ticker)
    p = TradeProposal(
        proposal_id=uuid4().hex,
        call_id=call.call_id,
        asset_class=call.asset_class or "equity",
        ticker=call.ticker,
        direction=call.direction,
        proposed_entry_price=proposed_entry_price,
        proposed_stop=call.stop_loss,
        proposed_target=call.target_price,
        instrument_summary=instrument_summary,
        status="pending",
        created_at=datetime.utcnow(),
        expires_at=session_close_expiry(segment),
    )
    db.add(p); db.commit()
    return p


def expire_stale(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.utcnow()
    stale = (db.query(TradeProposal)
               .filter(TradeProposal.status == "pending",
                       TradeProposal.expires_at <= now).all())
    for p in stale:
        p.status = "expired"
        p.decided_at = now
    if stale:
        db.commit()
    return len(stale)


def list_pending(db: Session) -> list[TradeProposal]:
    expire_stale(db)
    return (db.query(TradeProposal)
              .filter_by(status="pending")
              .order_by(TradeProposal.created_at.desc()).all())
