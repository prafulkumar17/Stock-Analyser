"""FastAPI endpoints for the propose->approve->open workflow."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.data.database import get_db
from src.options.approval import approve_proposal, reject_proposal, open_slots_available, MAX_OPEN_TRADES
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
    return {"max": MAX_OPEN_TRADES, "open": MAX_OPEN_TRADES - avail, "available": avail}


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
