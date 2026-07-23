"""FastAPI endpoints for the propose->approve->open workflow."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.data.database import get_db
from src.options.approval import (
    approve_proposal, reject_proposal, open_slots_available, MAX_OPEN_TRADES,
    MAX_NEW_TRADES_PER_DAY, CAPITAL_INR, invested_inr, opened_today,
)
from src.options.proposals import list_pending

router = APIRouter(prefix="/proposals", tags=["proposals"])


@router.get("")
def get_proposals(db: Session = Depends(get_db)):
    return [
        {
            "proposal_id": p.proposal_id, "ticker": p.ticker,
            "direction": p.direction, "asset_class": p.asset_class,
            "proposed_entry_price": p.proposed_entry_price,
            "proposed_stop": p.proposed_stop, "proposed_target": p.proposed_target,
            "instrument_summary": p.instrument_summary,
            "created_at": p.created_at.isoformat(),
            "expires_at": p.expires_at.isoformat(),
        }
        for p in list_pending(db)
    ]


@router.get("/slots")
def get_slots(db: Session = Depends(get_db)):
    avail = open_slots_available(db)
    invested = invested_inr(db)
    return {
        # Legacy keys (concurrent-count ceiling) kept for the existing UI.
        "max": MAX_OPEN_TRADES, "open": MAX_OPEN_TRADES - avail, "available": avail,
        # The real limits: capital deployed + daily new-trade throttle.
        "capital_inr": CAPITAL_INR,
        "invested_inr": round(invested, 2),
        "deployed_pct": round(invested / CAPITAL_INR * 100, 1) if CAPITAL_INR else 0.0,
        "opened_today": opened_today(db),
        "daily_cap": MAX_NEW_TRADES_PER_DAY,
    }


@router.post("/{proposal_id}/approve")
def post_approve(proposal_id: str, db: Session = Depends(get_db)):
    res = approve_proposal(db, proposal_id)
    if not res.ok:
        raise HTTPException(status_code=409, detail=res.reason)
    return {"ok": True, "trade_id": res.trade_id}


@router.post("/{proposal_id}/reject")
def post_reject(proposal_id: str, db: Session = Depends(get_db)):
    if not reject_proposal(db, proposal_id):
        raise HTTPException(status_code=404, detail="proposal not found or not pending")
    return {"ok": True}
