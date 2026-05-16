"""
Portfolio service — turns ledger.xlsx into JSON DTOs.

The ledger workbook has six sheets. Three are read here:
  - Open Positions: equity + commodity (commodity is detected by
    ticker.startswith("MCX_") because the writer puts asset_class="equity"
    for MCX rows today). One row per equity/commodity paper trade.
  - Options:       options book. status="open" means active.
  - MF Picks:      mutual fund picks. status="open" means active.
  - Closed Positions: realized equity/commodity trades.
  - Daily Equity Curve: end-of-day snapshots, last row = latest.

Asset-class normalisation lives in `_asset_class_of` so the frontend
sees a single canonical "asset_class" tag and never has to inspect
ticker prefixes.
"""
from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any, Optional

from openpyxl import load_workbook

from src.portfolio.schemas import (
    AssetClass,
    ClosedTrade,
    ClosedTradesPayload,
    EquityCurvePayload,
    EquityCurveRow,
    Holding,
    HoldingsSnapshot,
    SummaryCards,
)


DEFAULT_LEDGER_PATH = "./ledger.xlsx"


# --------------------------------------------------------------------------- #
# xlsx I/O
# --------------------------------------------------------------------------- #

def _resolve_path(path: Optional[str]) -> str:
    return path or os.getenv("LEDGER_PATH", DEFAULT_LEDGER_PATH)


def _load_sheets(path: str) -> Optional[dict[str, list[dict]]]:
    """Read every sheet into a list of dicts keyed by header. None if missing."""
    if not os.path.exists(path):
        return None
    wb = load_workbook(path, data_only=True, read_only=True)
    out: dict[str, list[dict]] = {}
    for name in wb.sheetnames:
        ws = wb[name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            out[name] = []
            continue
        headers = list(rows[0])
        out[name] = [dict(zip(headers, r)) for r in rows[1:]]
    wb.close()
    return out


def _mtime(path: str) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(os.path.getmtime(path))
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# Coercion helpers — xlsx cells can be None or strings; never raise
# --------------------------------------------------------------------------- #

def _f(v: Any, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _i(v: Any, default: int = 0) -> int:
    if v is None or v == "":
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


def _s(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    return str(v)


def _dt(v: Any) -> Optional[datetime]:
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    return None


def _date(v: Any) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return None


# --------------------------------------------------------------------------- #
# Asset-class detection
# --------------------------------------------------------------------------- #

def _asset_class_of(row: dict) -> AssetClass:
    """Canonical asset class for a row from the Open or Closed sheet.

    MCX_* tickers carry asset_class="equity" in the writer today; treat
    them as commodity so the frontend never has to ticker-prefix-match.
    """
    ticker = (row.get("ticker") or "")
    if isinstance(ticker, str) and ticker.startswith("MCX_"):
        return "commodity"
    ac = row.get("asset_class") or "equity"
    if ac == "commodity":
        return "commodity"
    if ac == "option":
        return "option"
    if ac == "mf":
        return "mf"
    return "equity"


# --------------------------------------------------------------------------- #
# Row normalisers — turn raw sheet dicts into Holding / ClosedTrade
# --------------------------------------------------------------------------- #

def _holding_from_open(row: dict) -> Holding:
    ac = _asset_class_of(row)
    qty = _f(row.get("quantity"))
    entry = _f(row.get("entry_price"))
    ltp = _f(row.get("current_price")) or entry
    invested = _f(row.get("notional_inr"))
    pnl_inr = _f(row.get("unrealized_pnl_inr"))
    current_value = invested + pnl_inr  # algebraically consistent for BUY+SELL+REVERSE
    pnl_pct = _f(row.get("unrealized_pnl_pct"))

    tier = _i(row.get("tier")) if row.get("tier") is not None else None
    conflict = _s(row.get("conflict"))
    sub_parts = []
    if row.get("sector"):
        sub_parts.append(str(row["sector"]))
    if tier is not None:
        cl = conflict or "?"
        sub_parts.append(f"T{tier}/{cl}")
    instrument_sub = " · ".join(sub_parts) or None

    return Holding(
        trade_id=str(row.get("trade_id") or ""),
        asset_class=ac,
        instrument=str(row.get("ticker") or ""),
        instrument_sub=instrument_sub,
        direction=_s(row.get("direction")),
        quantity=qty,
        entry_price=entry,
        current_price=ltp,
        invested_inr=invested,
        current_value_inr=current_value,
        pnl_inr=pnl_inr,
        pnl_pct=pnl_pct,
        days_open=_i(row.get("days_open")),
        sector=_s(row.get("sector")),
        tier=tier,
        conflict=conflict,
        opened_at=_dt(row.get("opened_at")),
    )


def _holding_from_option(row: dict) -> Holding:
    underlying = row.get("underlying") or ""
    strike = row.get("strike")
    opt_type = row.get("option_type") or ""
    expiry = _date(row.get("expiry"))
    instrument = f"{underlying} {strike} {opt_type}".strip()
    sub_parts = []
    if expiry:
        sub_parts.append(f"Exp {expiry.isoformat()}")
    dte = row.get("days_to_expiry")
    if dte is not None:
        sub_parts.append(f"DTE {_i(dte)}")
    if row.get("sector"):
        sub_parts.append(str(row["sector"]))
    instrument_sub = " · ".join(sub_parts) or None

    lot_size = _f(row.get("lot_size"))
    lots = _f(row.get("lots"))
    qty_total = lot_size * lots
    entry = _f(row.get("entry_premium"))
    ltp = _f(row.get("current_premium")) or entry
    invested = _f(row.get("notional_inr"))
    pnl_inr = _f(row.get("pnl_inr"))
    current_value = invested + pnl_inr
    pnl_pct = _f(row.get("pnl_pct"))

    return Holding(
        trade_id=str(row.get("trade_id") or ""),
        asset_class="option",
        instrument=instrument,
        instrument_sub=instrument_sub,
        direction=_s(row.get("direction")),
        quantity=qty_total,
        entry_price=entry,
        current_price=ltp,
        invested_inr=invested,
        current_value_inr=current_value,
        pnl_inr=pnl_inr,
        pnl_pct=pnl_pct,
        days_open=_i(row.get("days_held")),
        sector=_s(row.get("sector")),
        opened_at=_dt(row.get("picked_at")),
    )


def _holding_from_mf(row: dict) -> Holding:
    scheme = row.get("scheme_name") or row.get("scheme_code") or ""
    sub_parts = []
    if row.get("category"):
        sub_parts.append(str(row["category"]))
    sharpe = row.get("sharpe_at_pick")
    if sharpe is not None:
        sub_parts.append(f"Sharpe {_f(sharpe):.2f}")
    instrument_sub = " · ".join(sub_parts) or None

    units = _f(row.get("units"))
    entry = _f(row.get("entry_nav"))
    ltp = _f(row.get("current_nav")) or entry
    invested = units * entry
    pnl_inr = _f(row.get("pnl_inr"))
    current_value = invested + pnl_inr
    pnl_pct = _f(row.get("pnl_pct"))

    return Holding(
        trade_id=str(row.get("trade_id") or ""),
        asset_class="mf",
        instrument=str(scheme),
        instrument_sub=instrument_sub,
        direction=None,
        quantity=units,
        entry_price=entry,
        current_price=ltp,
        invested_inr=invested,
        current_value_inr=current_value,
        pnl_inr=pnl_inr,
        pnl_pct=pnl_pct,
        days_open=_i(row.get("days_held")),
        sector=_s(row.get("sector")),
        opened_at=_dt(row.get("picked_at")),
    )


def _closed_trade_from_row(row: dict, fallback_asset_class: AssetClass = "equity") -> ClosedTrade:
    """Normalise a row from the Closed Positions sheet OR a closed Options row."""
    if "exit_premium" in row:
        # Closed option row from Options sheet
        underlying = row.get("underlying") or ""
        strike = row.get("strike")
        opt_type = row.get("option_type") or ""
        instrument = f"{underlying} {strike} {opt_type}".strip()
        entry = _f(row.get("entry_premium"))
        exit_p = _f(row.get("exit_premium"))
        asset_class: AssetClass = "option"
        closed_at = _dt(row.get("picked_at"))  # Options sheet has no closed_at; picked_at is closest
        # Realised P&L for options
        realized_inr = _f(row.get("pnl_inr"))
        realized_pct = _f(row.get("pnl_pct"))
        holding_days = _i(row.get("days_held"))
        exit_reason = _s(row.get("exit_reason")) or _s(row.get("status"))
        sector = _s(row.get("sector"))
        tier = None
        direction = _s(row.get("direction"))
    else:
        asset_class = _asset_class_of(row) if row.get("ticker") else fallback_asset_class
        # Closed Positions sheet can carry asset_class="option" for translated options
        # whose ticker is the option name. Trust the column.
        if row.get("asset_class") == "option":
            asset_class = "option"
        instrument = str(row.get("ticker") or "")
        entry = _f(row.get("entry_price"))
        exit_p = _f(row.get("exit_price"))
        closed_at = _dt(row.get("closed_at"))
        realized_inr = _f(row.get("realized_pnl_inr"))
        realized_pct = _f(row.get("realized_pnl_pct"))
        holding_days = _i(row.get("holding_days"))
        exit_reason = _s(row.get("exit_reason"))
        sector = _s(row.get("sector"))
        tier = _i(row.get("tier")) if row.get("tier") is not None else None
        direction = _s(row.get("direction"))

    return ClosedTrade(
        closed_at=closed_at,
        instrument=instrument,
        asset_class=asset_class,
        direction=direction,
        entry_price=entry,
        exit_price=exit_p,
        exit_reason=exit_reason,
        holding_days=holding_days,
        realized_pnl_inr=realized_inr,
        realized_pnl_pct=realized_pct,
        sector=sector,
        tier=tier,
    )


# --------------------------------------------------------------------------- #
# Summary card computation
# --------------------------------------------------------------------------- #

def _summary_from(
    holdings: list[Holding],
    equity_curve: list[dict],
) -> SummaryCards:
    invested = sum(h.invested_inr for h in holdings)
    current_value = sum(h.current_value_inr for h in holdings)
    overall_pnl = current_value - invested
    overall_pct = (overall_pnl / invested) if invested else 0.0

    last = equity_curve[-1] if equity_curve else {}
    prev = equity_curve[-2] if len(equity_curve) >= 2 else None

    realized_today = _f(last.get("realized_pnl_today"))
    unrealized_total = _f(last.get("unrealized_pnl_total"))
    pct_today = _f(last.get("pct_return_today"))
    cumret = _f(last.get("cumulative_return"))
    drawdown = _f(last.get("drawdown_from_peak"))
    cash = _f(last.get("cash_inr"))
    equity = _f(last.get("portfolio_equity"))
    as_of = _date(last.get("date"))

    if prev is not None:
        unreal_delta = unrealized_total - _f(prev.get("unrealized_pnl_total"))
    else:
        unreal_delta = 0.0
    today_pnl = realized_today + unreal_delta

    return SummaryCards(
        as_of=as_of,
        invested_inr=invested,
        current_value_inr=current_value,
        overall_pnl_inr=overall_pnl,
        overall_pnl_pct=overall_pct,
        today_pnl_inr=today_pnl,
        today_pnl_pct=pct_today,
        cash_inr=cash,
        portfolio_equity_inr=equity,
        cumulative_return=cumret,
        drawdown_from_peak=drawdown,
        n_open=len(holdings),
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def load_holdings_snapshot(path: Optional[str] = None) -> Optional[HoldingsSnapshot]:
    """Load summary cards + every open holding from all four asset classes.

    Returns None if the ledger file doesn't exist.
    """
    p = _resolve_path(path)
    sheets = _load_sheets(p)
    if sheets is None:
        return None

    # Open Positions shadows option / mf rows that are also recorded on their
    # dedicated sheets — filter those out here so we don't double-count.
    open_rows = [
        r for r in sheets.get("Open Positions", [])
        if r.get("asset_class") not in ("option", "mf")
    ]
    option_rows = [r for r in sheets.get("Options", []) if r.get("status") == "open"]
    mf_rows = [r for r in sheets.get("MF Picks", []) if r.get("status") == "open"]
    equity_curve = sheets.get("Daily Equity Curve", [])

    holdings: list[Holding] = []
    holdings.extend(_holding_from_open(r) for r in open_rows)
    holdings.extend(_holding_from_option(r) for r in option_rows)
    holdings.extend(_holding_from_mf(r) for r in mf_rows)

    summary = _summary_from(holdings, equity_curve)
    return HoldingsSnapshot(
        summary=summary,
        holdings=holdings,
        last_updated=datetime.now(),
        ledger_mtime=_mtime(p),
    )


def load_closed_trades(path: Optional[str] = None) -> Optional[ClosedTradesPayload]:
    """Load every closed trade (equity/commodity + closed options). Newest first."""
    p = _resolve_path(path)
    sheets = _load_sheets(p)
    if sheets is None:
        return None

    # Closed Positions already contains shadow rows for closed options
    # (asset_class="option"); pulling from the Options sheet too would
    # double-count them.
    closed = sheets.get("Closed Positions", [])

    trades: list[ClosedTrade] = []
    trades.extend(_closed_trade_from_row(r) for r in closed)

    trades.sort(key=lambda t: t.closed_at or datetime.min, reverse=True)

    total = sum(t.realized_pnl_inr for t in trades)
    wins = sum(1 for t in trades if t.realized_pnl_inr > 0)
    losses = sum(1 for t in trades if t.realized_pnl_inr < 0)

    return ClosedTradesPayload(
        trades=trades,
        total_realized_inr=total,
        wins=wins,
        losses=losses,
    )


def load_equity_curve(
    days: int = 14,
    path: Optional[str] = None,
) -> Optional[EquityCurvePayload]:
    """Last `days` rows from Daily Equity Curve (oldest → newest)."""
    p = _resolve_path(path)
    sheets = _load_sheets(p)
    if sheets is None:
        return None

    raw = sheets.get("Daily Equity Curve", [])
    tail = raw[-days:] if days > 0 else raw

    rows: list[EquityCurveRow] = []
    for r in tail:
        d = _date(r.get("date"))
        if d is None:
            continue
        rows.append(EquityCurveRow(
            date=d,
            realized_pnl_today=_f(r.get("realized_pnl_today")),
            unrealized_pnl_total=_f(r.get("unrealized_pnl_total")),
            cash_inr=_f(r.get("cash_inr")),
            open_positions_mtm=_f(r.get("open_positions_mtm")),
            portfolio_equity=_f(r.get("portfolio_equity")),
            pct_return_today=_f(r.get("pct_return_today")),
            cumulative_return=_f(r.get("cumulative_return")),
            drawdown_from_peak=_f(r.get("drawdown_from_peak")),
        ))

    return EquityCurvePayload(rows=rows)
