"""
JSON endpoints for the React Portfolio page.

These are the data-shaped counterparts to the existing HTML /portfolio route
(in portfolio_route.py). They both read the same ledger.xlsx via the shared
src.portfolio.service module — the HTML route can be migrated to use it
later, but it's left untouched here.
"""
from fastapi import APIRouter, HTTPException

from src.portfolio import service
from src.portfolio.schemas import (
    ClosedTradesPayload,
    EquityCurvePayload,
    HoldingsSnapshot,
)


router = APIRouter(prefix="/portfolio", tags=["Portfolio"])


@router.get("/holdings", response_model=HoldingsSnapshot)
def get_holdings():
    """Summary cards + every open holding across all four asset classes."""
    snap = service.load_holdings_snapshot()
    if snap is None:
        raise HTTPException(
            status_code=404,
            detail="Ledger file not found. It is rewritten by the "
                   "mark_to_market scheduler job — wait for the next "
                   "tick or trigger one manually.",
        )
    return snap


@router.get("/trades", response_model=ClosedTradesPayload)
def get_trades():
    """Every closed trade, newest first, with win/loss aggregates."""
    payload = service.load_closed_trades()
    if payload is None:
        raise HTTPException(status_code=404, detail="Ledger file not found.")
    return payload


@router.get("/equity-curve", response_model=EquityCurvePayload)
def get_equity_curve(days: int = 14):
    """Last `days` rows from Daily Equity Curve, oldest → newest."""
    payload = service.load_equity_curve(days=days)
    if payload is None:
        raise HTTPException(status_code=404, detail="Ledger file not found.")
    return payload
