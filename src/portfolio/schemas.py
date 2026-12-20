"""
Pydantic DTOs for /portfolio/* JSON endpoints.

The shapes are deliberately denormalised across the three asset classes
(equity, option, commodity) so the React frontend can render one
unified holdings table without per-row type-switching.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel


AssetClass = Literal["equity", "option", "commodity"]


class SummaryCards(BaseModel):
    as_of: Optional[date]
    invested_inr: float
    current_value_inr: float
    overall_pnl_inr: float
    overall_pnl_pct: float
    today_pnl_inr: float
    today_pnl_pct: float
    cash_inr: float
    portfolio_equity_inr: float
    cumulative_return: float
    drawdown_from_peak: float
    n_open: int


class Holding(BaseModel):
    trade_id: str
    asset_class: AssetClass
    instrument: str
    instrument_sub: Optional[str] = None
    direction: Optional[str] = None
    quantity: float
    entry_price: float
    current_price: float
    invested_inr: float
    current_value_inr: float
    pnl_inr: float
    pnl_pct: float
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    days_open: int
    sector: Optional[str] = None
    tier: Optional[int] = None
    conflict: Optional[str] = None
    opened_at: Optional[datetime] = None


class HoldingsSnapshot(BaseModel):
    summary: SummaryCards
    holdings: list[Holding]
    last_updated: datetime
    ledger_mtime: Optional[datetime] = None


class ClosedTrade(BaseModel):
    closed_at: Optional[datetime]
    instrument: str
    asset_class: AssetClass
    direction: Optional[str] = None
    entry_price: float
    exit_price: float
    exit_reason: Optional[str] = None
    holding_days: int
    realized_pnl_inr: float
    realized_pnl_pct: float
    sector: Optional[str] = None
    tier: Optional[int] = None


class ClosedTradesPayload(BaseModel):
    trades: list[ClosedTrade]
    total_realized_inr: float
    wins: int
    losses: int


class EquityCurveRow(BaseModel):
    date: date
    realized_pnl_today: float
    unrealized_pnl_total: float
    cash_inr: float
    open_positions_mtm: float
    portfolio_equity: float
    pct_return_today: float
    cumulative_return: float
    drawdown_from_peak: float


class EquityCurvePayload(BaseModel):
    rows: list[EquityCurveRow]
