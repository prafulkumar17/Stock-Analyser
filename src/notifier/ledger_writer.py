"""
openpyxl writer for the 4-sheet paper-trade ledger workbook.

Atomic write: writes to <path>.tmp first, then os.replace() to <path>.
This means the file is never half-written even if Excel has it open.

Sheets, in tab order:
1. Open Positions       — one row per open trade
2. Closed Positions     — one row per closed trade
3. Per-Cell Summary     — 9 cells of (tier × conflict) grid + ALL
4. Daily Equity Curve   — one row per day
"""
import os
from datetime import datetime, date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.data.database import PaperTrade
from src.notifier.ledger import STARTING_CAPITAL_INR


OPEN_HEADERS = [
    "trade_id", "call_id", "ticker", "direction", "asset_class", "sector",
    "tier", "conflict", "generated_by", "opened_at", "entry_price",
    "quantity", "notional_inr", "stop_loss", "target_price",
    "time_horizon_days", "expires_at",
    "current_price", "unrealized_pnl_inr", "unrealized_pnl_pct", "days_open",
]

CLOSED_HEADERS = OPEN_HEADERS[:20] + [
    "closed_at", "exit_price", "exit_reason",
    "realized_pnl_inr", "realized_pnl_pct", "holding_days",
]

CELL_HEADERS = [
    "cell", "total_trades", "open", "closed", "wins", "losses",
    "win_rate", "avg_winner_pct", "avg_loser_pct", "expectancy_pct",
    "total_realized_inr", "best_trade_pct", "worst_trade_pct",
]

EQUITY_HEADERS = [
    "date", "realized_pnl_today", "unrealized_pnl_total", "cash_inr",
    "open_positions_mtm", "portfolio_equity", "pct_return_today",
    "cumulative_return", "drawdown_from_peak",
]

MF_HEADERS = [
    "trade_id", "scheme_code", "scheme_name", "category", "sector",
    "picked_at", "sharpe_at_pick", "entry_nav", "current_nav", "units",
    "status", "days_held", "pnl_pct", "pnl_inr", "exit_nav",
]

OPTION_HEADERS = [
    "trade_id", "straddle_id", "underlying", "strike", "expiry", "option_type",
    "direction", "source", "sector",
    "picked_at", "entry_premium", "current_premium",
    "lot_size", "lots", "notional_inr",
    "status", "days_to_expiry", "days_held",
    "pnl_pct", "pnl_inr", "exit_premium", "exit_reason",
    # Decision-support snapshot (entry vs current).
    "entry_underlying_spot", "current_underlying_spot",
    "entry_iv", "current_iv",
    "entry_delta", "current_delta",
    "entry_theta", "current_theta",
    "entry_gamma", "entry_vega",
    "entry_oi", "entry_volume",
    "entry_bid", "entry_ask",
]

GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
BOLD = Font(bold=True)
BOLD_STRIKE = Font(bold=True, strike=True)


def write_ledger_workbook(db: Session, path: str) -> None:
    """Build the workbook in memory then atomically replace the target file."""
    wb = Workbook()
    # Remove the default sheet
    wb.remove(wb.active)

    _write_open_sheet(wb, db)
    _write_closed_sheet(wb, db)
    _write_per_cell_sheet(wb, db)
    _write_equity_sheet(wb, db)
    _write_mf_sheet(wb, db)
    _write_options_sheet(wb, db)         # NEW

    tmp = path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, path)


def _write_open_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Open Positions")
    for col, h in enumerate(OPEN_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter_by(status="open")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        unrealized_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                          if t.notional_inr else 0.0)
        days_open = (now - t.opened_at).days if t.opened_at else 0
        values = [
            t.trade_id[:8], t.call_id[:8], t.ticker, t.direction, t.asset_class,
            t.sector, t.tier, t.conflict_bucket, t.generated_by,
            t.opened_at, t.entry_price, t.quantity, t.notional_inr,
            t.stop_loss, t.target_price, t.time_horizon_days, t.expires_at,
            t.current_price, t.unrealized_pnl_inr, unrealized_pct, days_open,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)


def _write_closed_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Closed Positions")
    for col, h in enumerate(CLOSED_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.status != "open")
              .order_by(desc(PaperTrade.closed_at))
              .all())

    for i, t in enumerate(rows, 2):
        unrealized_pct = 0.0  # closed has no unrealized
        days_open = (t.closed_at - t.opened_at).days if t.opened_at and t.closed_at else 0
        holding_days = days_open
        values = [
            t.trade_id[:8], t.call_id[:8], t.ticker, t.direction, t.asset_class,
            t.sector, t.tier, t.conflict_bucket, t.generated_by,
            t.opened_at, t.entry_price, t.quantity, t.notional_inr,
            t.stop_loss, t.target_price, t.time_horizon_days, t.expires_at,
            t.current_price, t.unrealized_pnl_inr, unrealized_pct,
            t.closed_at, t.exit_price, t.exit_reason,
            t.realized_pnl_inr, t.realized_pnl_pct, holding_days,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)


def _write_per_cell_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Per-Cell Summary")
    for col, h in enumerate(CELL_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    cells = []
    for tier in (1, 2, 3):
        for conflict in ("Confirmed", "News-only", "Conflicted"):
            cells.append((f"T{tier}/{conflict}", tier, conflict))
    cells.append(("ALL", None, None))

    # Compute stats per cell, track best/worst expectancy for highlighting
    cell_stats = []
    best_idx = -1
    worst_idx = -1
    best_exp = float("-inf")
    worst_exp = float("inf")

    for idx, (label, tier, conflict) in enumerate(cells):
        q = db.query(PaperTrade).filter(PaperTrade.asset_class == "equity")
        if tier is not None:
            q = q.filter(PaperTrade.tier == tier,
                         PaperTrade.conflict_bucket == conflict)
        trades = q.all()

        total = len(trades)
        opens = sum(1 for t in trades if t.status == "open")
        closed = [t for t in trades if t.status != "open"]
        wins = [t for t in closed if (t.realized_pnl_inr or 0) > 0]
        losses = [t for t in closed if (t.realized_pnl_inr or 0) <= 0]

        n_closed = len(closed)
        win_rate = len(wins) / n_closed if n_closed else 0.0
        avg_winner = (sum((t.realized_pnl_pct or 0) for t in wins) / len(wins)
                      if wins else 0.0)
        avg_loser = (sum((t.realized_pnl_pct or 0) for t in losses) / len(losses)
                     if losses else 0.0)
        expectancy = win_rate * avg_winner + (1 - win_rate) * avg_loser
        total_pnl = sum((t.realized_pnl_inr or 0) for t in closed)
        best = max((t.realized_pnl_pct or 0) for t in closed) if closed else 0.0
        worst = min((t.realized_pnl_pct or 0) for t in closed) if closed else 0.0

        cell_stats.append({
            "label": label, "total": total, "open": opens,
            "closed": n_closed, "wins": len(wins), "losses": len(losses),
            "win_rate": win_rate, "avg_winner": avg_winner,
            "avg_loser": avg_loser, "expectancy": expectancy,
            "total_pnl": total_pnl, "best": best, "worst": worst,
        })

        # Track best/worst (excluding ALL row)
        if label != "ALL" and n_closed > 0:
            if expectancy > best_exp:
                best_exp = expectancy
                best_idx = idx
            if expectancy < worst_exp:
                worst_exp = expectancy
                worst_idx = idx

    for i, s in enumerate(cell_stats, 2):
        values = [
            s["label"], s["total"], s["open"], s["closed"],
            s["wins"], s["losses"], s["win_rate"],
            s["avg_winner"], s["avg_loser"], s["expectancy"],
            s["total_pnl"], s["best"], s["worst"],
        ]
        for col, v in enumerate(values, 1):
            cell = ws.cell(row=i, column=col, value=v)
            # Conditional formatting on expectancy column
            if col == 10:  # expectancy_pct column
                if s["expectancy"] > 0:
                    cell.fill = GREEN_FILL
                elif s["expectancy"] < 0:
                    cell.fill = RED_FILL
        # Highlight best/worst rows in the cell label column
        if (i - 2) == best_idx:
            ws.cell(row=i, column=1).font = BOLD
        elif (i - 2) == worst_idx:
            ws.cell(row=i, column=1).font = BOLD_STRIKE


def _write_equity_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Daily Equity Curve")
    for col, h in enumerate(EQUITY_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    # Rebuild equity curve from all trades
    all_trades = db.query(PaperTrade).order_by(PaperTrade.opened_at).all()
    if not all_trades:
        return

    inception_date = min(t.opened_at for t in all_trades).date()
    today = date.today()

    cash = STARTING_CAPITAL_INR
    peak = STARTING_CAPITAL_INR
    prev_equity = STARTING_CAPITAL_INR
    cumulative_realized = 0.0

    cur = inception_date
    row = 2
    while cur <= today:
        # Realized P&L from trades closed ON this date
        closed_today = [t for t in all_trades
                        if t.closed_at and t.closed_at.date() == cur]
        realized_today = sum((t.realized_pnl_inr or 0) for t in closed_today)
        cumulative_realized += realized_today

        # Open positions as of end of `cur`
        open_as_of_cur = [
            t for t in all_trades
            if t.opened_at and t.opened_at.date() <= cur and not (
                t.closed_at and t.closed_at.date() <= cur
            )
        ]
        # MTM uses last_marked_at if before/on cur, else entry_price
        unrealized = sum((t.unrealized_pnl_inr or 0) for t in open_as_of_cur)
        open_mtm = sum(t.notional_inr for t in open_as_of_cur) + unrealized

        # Cash balance: starting + cumulative realized − notional currently
        # tied up in open positions
        cash = STARTING_CAPITAL_INR + cumulative_realized - sum(
            t.notional_inr for t in open_as_of_cur
        )
        equity = cash + open_mtm

        pct_return_today = ((equity - prev_equity) / prev_equity
                            if prev_equity > 0 else 0.0)
        cumulative_return = (equity - STARTING_CAPITAL_INR) / STARTING_CAPITAL_INR
        peak = max(peak, equity)
        drawdown = (equity - peak) / peak if peak > 0 else 0.0

        ws.cell(row=row, column=1, value=cur)
        ws.cell(row=row, column=2, value=realized_today)
        ws.cell(row=row, column=3, value=unrealized)
        ws.cell(row=row, column=4, value=cash)
        ws.cell(row=row, column=5, value=open_mtm)
        ws.cell(row=row, column=6, value=equity)
        ws.cell(row=row, column=7, value=pct_return_today)
        ws.cell(row=row, column=8, value=cumulative_return)
        ws.cell(row=row, column=9, value=drawdown)

        prev_equity = equity
        cur = cur + timedelta(days=1)
        row += 1


def _write_mf_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("MF Picks")
    for col, h in enumerate(MF_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.asset_class == "mf")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        days_held = (now - t.opened_at).days if t.opened_at else 0
        if t.status != "open":
            pnl_inr = t.realized_pnl_inr
            pnl_pct = t.realized_pnl_pct
        else:
            pnl_inr = t.unrealized_pnl_inr
            pnl_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                       if t.notional_inr else 0.0)
        values = [
            t.trade_id[:8], t.mf_scheme_code, t.mf_scheme_name,
            t.mf_category, t.sector, t.opened_at, t.sharpe_at_pick,
            t.entry_price, t.current_price, t.quantity,
            t.status, days_held, pnl_pct, pnl_inr, t.exit_price,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)


def _write_options_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Options")
    for col, h in enumerate(OPTION_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.asset_class == "option")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    today_d = date.today()
    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        days_to_expiry = (t.option_expiry - today_d).days if t.option_expiry else None
        days_held = (now - t.opened_at).days if t.opened_at else 0
        if t.status != "open":
            pnl_inr = t.realized_pnl_inr
            pnl_pct = t.realized_pnl_pct
        else:
            pnl_inr = t.unrealized_pnl_inr
            pnl_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                       if t.notional_inr else 0.0)
        source = ("translation" if t.generated_by == "option_translation"
                  else "proactive" if t.generated_by == "option_proactive"
                  else t.generated_by or "")
        values = [
            t.trade_id[:8],
            (t.straddle_id[:8] if t.straddle_id else None),
            t.option_underlying,
            t.option_strike,
            t.option_expiry,
            t.option_type,
            t.direction,
            source,
            t.sector,
            t.opened_at,
            t.entry_price,         # entry_premium reuses entry_price column
            t.current_price,       # current_premium
            t.option_lot_size,
            t.option_lots,
            t.notional_inr,
            t.status,
            days_to_expiry,
            days_held,
            pnl_pct,
            pnl_inr,
            t.exit_price,
            t.exit_reason,
            # Decision-support snapshot
            t.entry_underlying_spot, t.current_underlying_spot,
            t.entry_iv, t.current_iv,
            t.entry_delta, t.current_delta,
            t.entry_theta, t.current_theta,
            t.entry_gamma, t.entry_vega,
            t.entry_oi, t.entry_volume,
            t.entry_bid, t.entry_ask,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)
