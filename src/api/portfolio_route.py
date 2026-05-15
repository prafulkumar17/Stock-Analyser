"""
GET /portfolio — user-facing HTML view of the paper-trade ledger.

Reads ledger.xlsx (the same artifact the mark_to_market job rewrites) and
renders a single self-contained page with:
  - top summary cards (equity, today's P&L, drawdown) from Daily Equity Curve
  - open positions grouped four ways: by asset class / sector / tier×conflict /
    flat sortable table
  - closed positions
  - last 14 days of equity curve

Why xlsx (not DB): keeps this view tied to the artifact the user already
inspects in Excel — same numbers, same staleness window. mark_to_market
rewrites it on every scheduler tick.
"""
import html
import os
from datetime import date, datetime
from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from openpyxl import load_workbook


router = APIRouter(tags=["Portfolio"])


LEDGER_PATH = os.getenv("LEDGER_PATH", "./ledger.xlsx")


# --------------------------------------------------------------------------- #
# Workbook loading
# --------------------------------------------------------------------------- #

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


# --------------------------------------------------------------------------- #
# Formatters
# --------------------------------------------------------------------------- #

def _inr(v: Any, decimals: int = 0) -> str:
    if v is None or v == "":
        return "—"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"₹{f:,.{decimals}f}"


def _pct(v: Any, decimals: int = 2) -> str:
    if v is None or v == "":
        return "—"
    try:
        f = float(v) * 100.0
    except (TypeError, ValueError):
        return str(v)
    return f"{f:+.{decimals}f}%"


def _num(v: Any, decimals: int = 2) -> str:
    if v is None or v == "":
        return "—"
    try:
        return f"{float(v):,.{decimals}f}"
    except (TypeError, ValueError):
        return str(v)


def _dt(v: Any) -> str:
    if not v:
        return "—"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    return str(v)


def _date(v: Any) -> str:
    if not v:
        return "—"
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    return str(v)


def _pnl_class(v: Any) -> str:
    """CSS class for a P&L cell — 'pos', 'neg', or '' for zero/missing."""
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return ""
    if f > 0:
        return "pos"
    if f < 0:
        return "neg"
    return ""


def _e(s: Any) -> str:
    """HTML-escape arbitrary cell values."""
    return html.escape("" if s is None else str(s))


# --------------------------------------------------------------------------- #
# Section renderers
# --------------------------------------------------------------------------- #

def _render_summary(equity_rows: list[dict]) -> str:
    """Top-of-page cards from the most recent Daily Equity Curve row."""
    if not equity_rows:
        return "<section class='cards'><div class='card'>No equity history yet.</div></section>"

    last = equity_rows[-1]
    prev = equity_rows[-2] if len(equity_rows) > 1 else None

    equity = last.get("portfolio_equity") or 0.0
    cash = last.get("cash_inr") or 0.0
    mtm = last.get("open_positions_mtm") or 0.0
    realized_today = last.get("realized_pnl_today") or 0.0
    unrealized_total = last.get("unrealized_pnl_total") or 0.0
    pct_today = last.get("pct_return_today") or 0.0
    cumret = last.get("cumulative_return") or 0.0
    drawdown = last.get("drawdown_from_peak") or 0.0

    # Today's full P&L = realized today + change in unrealized vs yesterday
    if prev is not None:
        prev_unreal = prev.get("unrealized_pnl_total") or 0.0
        unreal_delta_today = unrealized_total - prev_unreal
    else:
        unreal_delta_today = 0.0
    total_today = realized_today + unreal_delta_today

    as_of = _date(last.get("date"))

    def card(title: str, value: str, sub: str = "", cls: str = "") -> str:
        sub_html = f"<div class='sub'>{sub}</div>" if sub else ""
        return (
            f"<div class='card {cls}'>"
            f"<div class='lbl'>{title}</div>"
            f"<div class='val'>{value}</div>"
            f"{sub_html}</div>"
        )

    return (
        f"<section class='summary'>"
        f"<div class='asof'>As of <strong>{_e(as_of)}</strong> "
        f"&middot; from {_e(os.path.basename(LEDGER_PATH))}</div>"
        f"<div class='cards'>"
        + card("Portfolio Equity", _inr(equity))
        + card(
            "Today's P&L",
            f"<span class='{_pnl_class(total_today)}'>{_inr(total_today)}</span>",
            f"<span class='{_pnl_class(pct_today)}'>{_pct(pct_today)}</span>",
        )
        + card(
            "Realized today",
            f"<span class='{_pnl_class(realized_today)}'>{_inr(realized_today)}</span>",
        )
        + card(
            "Unrealized total",
            f"<span class='{_pnl_class(unrealized_total)}'>{_inr(unrealized_total)}</span>",
        )
        + card("Cash", _inr(cash))
        + card("Open MTM", _inr(mtm))
        + card(
            "Cumulative",
            f"<span class='{_pnl_class(cumret)}'>{_pct(cumret)}</span>",
        )
        + card(
            "Drawdown",
            f"<span class='{_pnl_class(drawdown)}'>{_pct(drawdown)}</span>",
        )
        + "</div></section>"
    )


def _render_open_equity(rows: list[dict]) -> str:
    eq = [r for r in rows if (r.get("asset_class") or "equity") == "equity"]
    if not eq:
        return "<p class='empty'>No open equity positions.</p>"
    head = (
        "<tr>"
        "<th>Ticker</th><th>Dir</th><th>Sector</th><th>Tier/Conflict</th>"
        "<th>Opened</th><th class='r'>Entry</th><th class='r'>LTP</th>"
        "<th class='r'>Qty</th><th class='r'>Notional</th>"
        "<th class='r'>Stop</th><th class='r'>Target</th>"
        "<th class='r'>Days</th><th class='r'>Unrealized ₹</th>"
        "<th class='r'>%</th>"
        "</tr>"
    )
    body = []
    for r in eq:
        pnl = r.get("unrealized_pnl_inr")
        pct = r.get("unrealized_pnl_pct")
        body.append(
            "<tr>"
            f"<td><strong>{_e(r.get('ticker'))}</strong></td>"
            f"<td><span class='dir-{_e((r.get('direction') or '').lower())}'>"
            f"{_e(r.get('direction'))}</span></td>"
            f"<td>{_e(r.get('sector') or '—')}</td>"
            f"<td><span class='pill'>T{_e(r.get('tier'))}/"
            f"{_e(r.get('conflict'))}</span></td>"
            f"<td>{_e(_dt(r.get('opened_at')))}</td>"
            f"<td class='r'>{_num(r.get('entry_price'))}</td>"
            f"<td class='r'><strong>{_num(r.get('current_price'))}</strong></td>"
            f"<td class='r'>{_num(r.get('quantity'), 4)}</td>"
            f"<td class='r'>{_inr(r.get('notional_inr'))}</td>"
            f"<td class='r'>{_num(r.get('stop_loss'))}</td>"
            f"<td class='r'>{_num(r.get('target_price'))}</td>"
            f"<td class='r'>{_e(r.get('days_open'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_open_options(rows: list[dict]) -> str:
    opts = [r for r in rows if r.get("status") == "open"]
    if not opts:
        return "<p class='empty'>No open option positions.</p>"
    head = (
        "<tr>"
        "<th>Underlying</th><th class='r'>Strike</th><th>Expiry</th>"
        "<th>CE/PE</th><th>Dir</th><th>Sector</th>"
        "<th>Picked</th><th class='r'>Entry ₹</th><th class='r'>LTP ₹</th>"
        "<th class='r'>Lot×Lots</th><th class='r'>Notional</th>"
        "<th class='r'>DTE</th><th class='r'>P&amp;L ₹</th><th class='r'>%</th>"
        "</tr>"
    )
    body = []
    for r in opts:
        pnl = r.get("pnl_inr"); pct = r.get("pnl_pct")
        body.append(
            "<tr>"
            f"<td><strong>{_e(r.get('underlying'))}</strong></td>"
            f"<td class='r'>{_num(r.get('strike'), 0)}</td>"
            f"<td>{_e(_date(r.get('expiry')))}</td>"
            f"<td>{_e(r.get('option_type'))}</td>"
            f"<td><span class='dir-{_e((r.get('direction') or '').lower())}'>"
            f"{_e(r.get('direction'))}</span></td>"
            f"<td>{_e(r.get('sector') or '—')}</td>"
            f"<td>{_e(_dt(r.get('picked_at')))}</td>"
            f"<td class='r'>{_num(r.get('entry_premium'))}</td>"
            f"<td class='r'><strong>{_num(r.get('current_premium'))}</strong></td>"
            f"<td class='r'>{_e(r.get('lot_size'))}×{_e(r.get('lots'))}</td>"
            f"<td class='r'>{_inr(r.get('notional_inr'))}</td>"
            f"<td class='r'>{_e(r.get('days_to_expiry'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_open_mf(rows: list[dict]) -> str:
    mfs = [r for r in rows if r.get("status") == "open"]
    if not mfs:
        return "<p class='empty'>No open mutual-fund positions.</p>"
    head = (
        "<tr>"
        "<th>Scheme</th><th>Category</th><th>Picked</th>"
        "<th class='r'>Sharpe</th><th class='r'>Entry NAV</th>"
        "<th class='r'>Cur NAV</th><th class='r'>Units</th>"
        "<th class='r'>Days</th><th class='r'>P&amp;L ₹</th><th class='r'>%</th>"
        "</tr>"
    )
    body = []
    for r in mfs:
        pnl = r.get("pnl_inr"); pct = r.get("pnl_pct")
        body.append(
            "<tr>"
            f"<td><strong>{_e(r.get('scheme_name') or r.get('scheme_code'))}</strong>"
            f"<div class='sub'>{_e(r.get('scheme_code'))}</div></td>"
            f"<td>{_e(r.get('category') or '—')}</td>"
            f"<td>{_e(_dt(r.get('picked_at')))}</td>"
            f"<td class='r'>{_num(r.get('sharpe_at_pick'))}</td>"
            f"<td class='r'>{_num(r.get('entry_nav'))}</td>"
            f"<td class='r'><strong>{_num(r.get('current_nav'))}</strong></td>"
            f"<td class='r'>{_num(r.get('units'), 4)}</td>"
            f"<td class='r'>{_e(r.get('days_held'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_open_commodity(rows: list[dict]) -> str:
    cm = [r for r in rows if (r.get("asset_class") or "") == "commodity"
          or (r.get("ticker") or "").startswith("MCX_")]
    if not cm:
        return ("<p class='empty'>No open commodity positions. "
                "(MCX pricing currently fails — see backend status.)</p>")
    head = (
        "<tr><th>Ticker</th><th>Dir</th><th>Opened</th>"
        "<th class='r'>Entry</th><th class='r'>LTP</th>"
        "<th class='r'>Qty</th><th class='r'>Notional</th>"
        "<th class='r'>Days</th><th class='r'>Unrealized ₹</th><th class='r'>%</th></tr>"
    )
    body = []
    for r in cm:
        pnl = r.get("unrealized_pnl_inr"); pct = r.get("unrealized_pnl_pct")
        body.append(
            "<tr>"
            f"<td><strong>{_e(r.get('ticker'))}</strong></td>"
            f"<td>{_e(r.get('direction'))}</td>"
            f"<td>{_e(_dt(r.get('opened_at')))}</td>"
            f"<td class='r'>{_num(r.get('entry_price'))}</td>"
            f"<td class='r'>{_num(r.get('current_price'))}</td>"
            f"<td class='r'>{_num(r.get('quantity'), 4)}</td>"
            f"<td class='r'>{_inr(r.get('notional_inr'))}</td>"
            f"<td class='r'>{_e(r.get('days_open'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_by_sector(open_rows: list[dict]) -> str:
    """Aggregate open equity positions by sector."""
    eq = [r for r in open_rows if (r.get("asset_class") or "equity") == "equity"]
    if not eq:
        return "<p class='empty'>No open equity positions to group.</p>"

    buckets: dict[str, dict] = {}
    for r in eq:
        sec = r.get("sector") or "Other"
        b = buckets.setdefault(sec, {
            "n": 0, "notional": 0.0, "pnl": 0.0, "tickers": [],
        })
        b["n"] += 1
        b["notional"] += float(r.get("notional_inr") or 0)
        b["pnl"] += float(r.get("unrealized_pnl_inr") or 0)
        b["tickers"].append(r.get("ticker") or "?")

    total_notional = sum(b["notional"] for b in buckets.values()) or 1.0
    head = (
        "<tr><th>Sector</th><th class='r'>Positions</th>"
        "<th class='r'>Notional</th><th class='r'>% of book</th>"
        "<th class='r'>Unrealized ₹</th><th>Tickers</th></tr>"
    )
    body = []
    for sec in sorted(buckets, key=lambda k: -buckets[k]["notional"]):
        b = buckets[sec]
        body.append(
            "<tr>"
            f"<td><strong>{_e(sec)}</strong></td>"
            f"<td class='r'>{b['n']}</td>"
            f"<td class='r'>{_inr(b['notional'])}</td>"
            f"<td class='r'>{_pct(b['notional'] / total_notional)}</td>"
            f"<td class='r {_pnl_class(b['pnl'])}'>{_inr(b['pnl'])}</td>"
            f"<td class='tickers'>{_e(', '.join(b['tickers']))}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_per_cell(cell_rows: list[dict]) -> str:
    if not cell_rows:
        return "<p class='empty'>No per-cell data.</p>"
    head = (
        "<tr><th>Cell</th><th class='r'>Total</th><th class='r'>Open</th>"
        "<th class='r'>Closed</th><th class='r'>Wins</th><th class='r'>Losses</th>"
        "<th class='r'>Win rate</th><th class='r'>Avg win</th>"
        "<th class='r'>Avg loss</th><th class='r'>Expectancy</th>"
        "<th class='r'>Realized ₹</th>"
        "<th class='r'>Best</th><th class='r'>Worst</th></tr>"
    )
    body = []
    for r in cell_rows:
        exp = r.get("expectancy_pct")
        body.append(
            "<tr>"
            f"<td><strong>{_e(r.get('cell'))}</strong></td>"
            f"<td class='r'>{_e(r.get('total_trades'))}</td>"
            f"<td class='r'>{_e(r.get('open'))}</td>"
            f"<td class='r'>{_e(r.get('closed'))}</td>"
            f"<td class='r pos'>{_e(r.get('wins'))}</td>"
            f"<td class='r neg'>{_e(r.get('losses'))}</td>"
            f"<td class='r'>{_pct(r.get('win_rate'), 1)}</td>"
            f"<td class='r pos'>{_pct(r.get('avg_winner_pct'))}</td>"
            f"<td class='r neg'>{_pct(r.get('avg_loser_pct'))}</td>"
            f"<td class='r {_pnl_class(exp)}'><strong>{_pct(exp)}</strong></td>"
            f"<td class='r {_pnl_class(r.get('total_realized_inr'))}'>"
            f"{_inr(r.get('total_realized_inr'))}</td>"
            f"<td class='r pos'>{_pct(r.get('best_trade_pct'))}</td>"
            f"<td class='r neg'>{_pct(r.get('worst_trade_pct'))}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_open_flat(open_rows: list[dict]) -> str:
    if not open_rows:
        return "<p class='empty'>No open positions.</p>"
    head = (
        "<tr><th>Asset</th><th>Ticker</th><th>Dir</th><th>Sector</th>"
        "<th>Tier</th><th>Opened</th>"
        "<th class='r'>Entry</th><th class='r'>LTP</th>"
        "<th class='r'>Notional</th><th class='r'>Days</th>"
        "<th class='r'>P&amp;L ₹</th><th class='r'>%</th></tr>"
    )
    body = []
    for r in open_rows:
        pnl = r.get("unrealized_pnl_inr"); pct = r.get("unrealized_pnl_pct")
        body.append(
            "<tr>"
            f"<td><span class='pill'>{_e(r.get('asset_class') or 'equity')}</span></td>"
            f"<td><strong>{_e(r.get('ticker'))}</strong></td>"
            f"<td><span class='dir-{_e((r.get('direction') or '').lower())}'>"
            f"{_e(r.get('direction'))}</span></td>"
            f"<td>{_e(r.get('sector') or '—')}</td>"
            f"<td>T{_e(r.get('tier'))}/{_e(r.get('conflict'))}</td>"
            f"<td>{_e(_dt(r.get('opened_at')))}</td>"
            f"<td class='r'>{_num(r.get('entry_price'))}</td>"
            f"<td class='r'><strong>{_num(r.get('current_price'))}</strong></td>"
            f"<td class='r'>{_inr(r.get('notional_inr'))}</td>"
            f"<td class='r'>{_e(r.get('days_open'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid sortable'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_closed(rows: list[dict]) -> str:
    if not rows:
        return "<p class='empty'>No closed trades yet.</p>"
    # Newest first
    rows = sorted(
        rows,
        key=lambda r: r.get("closed_at") or datetime.min,
        reverse=True,
    )
    head = (
        "<tr><th>Closed</th><th>Ticker</th><th>Dir</th><th>Asset</th>"
        "<th>Sector</th><th>Tier</th>"
        "<th class='r'>Entry</th><th class='r'>Exit</th>"
        "<th>Reason</th><th class='r'>Held</th>"
        "<th class='r'>Realized ₹</th><th class='r'>%</th></tr>"
    )
    body = []
    for r in rows:
        pnl = r.get("realized_pnl_inr"); pct = r.get("realized_pnl_pct")
        body.append(
            "<tr>"
            f"<td>{_e(_dt(r.get('closed_at')))}</td>"
            f"<td><strong>{_e(r.get('ticker'))}</strong></td>"
            f"<td><span class='dir-{_e((r.get('direction') or '').lower())}'>"
            f"{_e(r.get('direction'))}</span></td>"
            f"<td>{_e(r.get('asset_class'))}</td>"
            f"<td>{_e(r.get('sector') or '—')}</td>"
            f"<td>T{_e(r.get('tier'))}/{_e(r.get('conflict'))}</td>"
            f"<td class='r'>{_num(r.get('entry_price'))}</td>"
            f"<td class='r'>{_num(r.get('exit_price'))}</td>"
            f"<td><span class='pill'>{_e(r.get('exit_reason'))}</span></td>"
            f"<td class='r'>{_e(r.get('holding_days'))}</td>"
            f"<td class='r {_pnl_class(pnl)}'>{_inr(pnl)}</td>"
            f"<td class='r {_pnl_class(pct)}'>{_pct(pct)}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


def _render_equity_tail(equity_rows: list[dict], n: int = 14) -> str:
    if not equity_rows:
        return "<p class='empty'>No daily equity history.</p>"
    tail = equity_rows[-n:]
    head = (
        "<tr><th>Date</th><th class='r'>Realized today</th>"
        "<th class='r'>Unrealized total</th><th class='r'>Cash</th>"
        "<th class='r'>Open MTM</th><th class='r'>Equity</th>"
        "<th class='r'>% today</th><th class='r'>Cumulative</th>"
        "<th class='r'>Drawdown</th></tr>"
    )
    body = []
    for r in tail:
        body.append(
            "<tr>"
            f"<td>{_e(_date(r.get('date')))}</td>"
            f"<td class='r {_pnl_class(r.get('realized_pnl_today'))}'>"
            f"{_inr(r.get('realized_pnl_today'))}</td>"
            f"<td class='r {_pnl_class(r.get('unrealized_pnl_total'))}'>"
            f"{_inr(r.get('unrealized_pnl_total'))}</td>"
            f"<td class='r'>{_inr(r.get('cash_inr'))}</td>"
            f"<td class='r'>{_inr(r.get('open_positions_mtm'))}</td>"
            f"<td class='r'><strong>{_inr(r.get('portfolio_equity'))}</strong></td>"
            f"<td class='r {_pnl_class(r.get('pct_return_today'))}'>"
            f"{_pct(r.get('pct_return_today'))}</td>"
            f"<td class='r {_pnl_class(r.get('cumulative_return'))}'>"
            f"{_pct(r.get('cumulative_return'))}</td>"
            f"<td class='r {_pnl_class(r.get('drawdown_from_peak'))}'>"
            f"{_pct(r.get('drawdown_from_peak'))}</td>"
            "</tr>"
        )
    return f"<table class='grid'><thead>{head}</thead><tbody>{''.join(body)}</tbody></table>"


# --------------------------------------------------------------------------- #
# Page assembly
# --------------------------------------------------------------------------- #

# CSS-only tab pattern via radio inputs — no JS needed for the four group views.
_CSS = """
:root {
  --bg: #0f172a; --panel: #1e293b; --panel-2: #0b1220;
  --text: #e2e8f0; --muted: #94a3b8; --border: #334155;
  --pos: #22c55e; --neg: #ef4444; --accent: #38bdf8;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}
header {
  padding: 20px 32px; border-bottom: 1px solid var(--border);
  display: flex; justify-content: space-between; align-items: baseline;
  background: linear-gradient(180deg, #111c33, var(--bg));
}
header h1 { margin: 0; font-size: 20px; font-weight: 600; letter-spacing: 0.3px; }
header .meta { color: var(--muted); font-size: 12px; }
main { padding: 24px 32px 64px; max-width: 1400px; margin: 0 auto; }
section { margin-bottom: 36px; }
section h2 {
  font-size: 13px; font-weight: 600; letter-spacing: 1.2px;
  color: var(--muted); text-transform: uppercase;
  margin: 0 0 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border);
}
.summary .asof { color: var(--muted); font-size: 12px; margin-bottom: 12px; }
.cards {
  display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
}
.card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 14px 16px;
}
.card .lbl { font-size: 11px; color: var(--muted);
  text-transform: uppercase; letter-spacing: 0.8px; }
.card .val {
  font: 600 22px/1.2 "SF Mono", Menlo, Consolas, monospace; margin-top: 6px;
}
.card .sub {
  font: 500 13px/1.2 "SF Mono", Menlo, Consolas, monospace;
  color: var(--muted); margin-top: 4px;
}

/* CSS-only tabs */
.tabs { display: flex; flex-direction: column; }
.tabs input[type=radio] { display: none; }
.tabs .labels {
  display: flex; gap: 4px; flex-wrap: wrap;
  border-bottom: 1px solid var(--border); margin-bottom: 16px;
}
.tabs label {
  padding: 8px 14px; cursor: pointer; color: var(--muted);
  border-bottom: 2px solid transparent; user-select: none; font-weight: 500;
}
.tabs label:hover { color: var(--text); }
.tabs .panel { display: none; }
.tabs #tab-class:checked ~ .labels label[for=tab-class],
.tabs #tab-sector:checked ~ .labels label[for=tab-sector],
.tabs #tab-cell:checked   ~ .labels label[for=tab-cell],
.tabs #tab-flat:checked   ~ .labels label[for=tab-flat] {
  color: var(--accent); border-bottom-color: var(--accent);
}
.tabs #tab-class:checked  ~ .panels #panel-class,
.tabs #tab-sector:checked ~ .panels #panel-sector,
.tabs #tab-cell:checked   ~ .panels #panel-cell,
.tabs #tab-flat:checked   ~ .panels #panel-flat { display: block; }

/* sub-tabs for asset class */
.subtabs { display: flex; flex-direction: column; }
.subtabs input[type=radio] { display: none; }
.subtabs .labels {
  display: flex; gap: 12px; margin-bottom: 12px;
  font-size: 12px; color: var(--muted);
}
.subtabs label {
  padding: 4px 10px; border: 1px solid var(--border); border-radius: 999px;
  cursor: pointer; user-select: none;
}
.subtabs label:hover { color: var(--text); }
.subtabs .sub-panel { display: none; }
.subtabs #st-eq:hover, .subtabs #st-opt:hover { color: var(--text); }
.subtabs #st-eq:checked  ~ .labels label[for=st-eq]  { color: var(--accent); border-color: var(--accent); }
.subtabs #st-opt:checked ~ .labels label[for=st-opt] { color: var(--accent); border-color: var(--accent); }
.subtabs #st-mf:checked  ~ .labels label[for=st-mf]  { color: var(--accent); border-color: var(--accent); }
.subtabs #st-cm:checked  ~ .labels label[for=st-cm]  { color: var(--accent); border-color: var(--accent); }
.subtabs #st-eq:checked  ~ .panels #sp-eq,
.subtabs #st-opt:checked ~ .panels #sp-opt,
.subtabs #st-mf:checked  ~ .panels #sp-mf,
.subtabs #st-cm:checked  ~ .panels #sp-cm { display: block; }

/* Tables */
table.grid {
  width: 100%; border-collapse: collapse; background: var(--panel);
  border: 1px solid var(--border); border-radius: 8px; overflow: hidden;
  font-variant-numeric: tabular-nums;
}
table.grid th, table.grid td {
  padding: 8px 12px; border-bottom: 1px solid var(--border);
  text-align: left; vertical-align: top;
}
table.grid thead th {
  background: var(--panel-2); position: sticky; top: 0;
  font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px;
  color: var(--muted); font-weight: 600;
}
table.grid tbody tr:hover { background: rgba(56,189,248,0.04); }
table.grid tbody tr:last-child td { border-bottom: 0; }
table.grid td.r, table.grid th.r { text-align: right;
  font-family: "SF Mono", Menlo, Consolas, monospace; }
table.grid .sub { color: var(--muted); font-size: 11px; }
table.grid .tickers {
  color: var(--muted); font-size: 12px;
  max-width: 480px; word-break: break-word;
}

.pos { color: var(--pos); }
.neg { color: var(--neg); }
.dir-buy { color: var(--pos); font-weight: 600; }
.dir-sell, .dir-reverse { color: var(--neg); font-weight: 600; }
.pill {
  background: var(--panel-2); border: 1px solid var(--border);
  padding: 2px 8px; border-radius: 999px; font-size: 11px; color: var(--muted);
}
.empty {
  padding: 16px; background: var(--panel); border: 1px dashed var(--border);
  border-radius: 6px; color: var(--muted); margin: 0;
}
.error {
  padding: 16px; background: #2a0e10; border: 1px solid var(--neg);
  border-radius: 6px; color: #fca5a5;
}
"""


def _render_page(sheets: dict[str, list[dict]]) -> str:
    open_rows = sheets.get("Open Positions", [])
    closed_rows = sheets.get("Closed Positions", [])
    cell_rows = sheets.get("Per-Cell Summary", [])
    equity_rows = sheets.get("Daily Equity Curve", [])
    options_rows = sheets.get("Options", [])
    mf_rows = sheets.get("MF Picks", [])

    summary = _render_summary(equity_rows)

    # Build the asset-class sub-tabs
    asset_class_section = (
        "<div class='subtabs'>"
        "<input type='radio' name='ac' id='st-eq' checked>"
        "<input type='radio' name='ac' id='st-opt'>"
        "<input type='radio' name='ac' id='st-mf'>"
        "<input type='radio' name='ac' id='st-cm'>"
        "<div class='labels'>"
        "<label for='st-eq'>Equity</label>"
        "<label for='st-opt'>Options</label>"
        "<label for='st-mf'>Mutual Funds</label>"
        "<label for='st-cm'>Commodity</label>"
        "</div>"
        "<div class='panels'>"
        f"<div class='sub-panel' id='sp-eq'>{_render_open_equity(open_rows)}</div>"
        f"<div class='sub-panel' id='sp-opt'>{_render_open_options(options_rows)}</div>"
        f"<div class='sub-panel' id='sp-mf'>{_render_open_mf(mf_rows)}</div>"
        f"<div class='sub-panel' id='sp-cm'>{_render_open_commodity(open_rows)}</div>"
        "</div></div>"
    )

    main_tabs = (
        "<div class='tabs'>"
        "<input type='radio' name='view' id='tab-class' checked>"
        "<input type='radio' name='view' id='tab-sector'>"
        "<input type='radio' name='view' id='tab-cell'>"
        "<input type='radio' name='view' id='tab-flat'>"
        "<div class='labels'>"
        "<label for='tab-class'>By Asset Class</label>"
        "<label for='tab-sector'>By Sector</label>"
        "<label for='tab-cell'>By Tier × Conflict</label>"
        "<label for='tab-flat'>Flat List</label>"
        "</div>"
        "<div class='panels'>"
        f"<div class='panel' id='panel-class'>{asset_class_section}</div>"
        f"<div class='panel' id='panel-sector'>{_render_by_sector(open_rows)}</div>"
        f"<div class='panel' id='panel-cell'>{_render_per_cell(cell_rows)}</div>"
        f"<div class='panel' id='panel-flat'>{_render_open_flat(open_rows)}</div>"
        "</div></div>"
    )

    n_open = len(open_rows)
    n_closed = len(closed_rows)
    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return f"""<!doctype html>
<html lang='en'>
<head>
<meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'>
<title>Portfolio · Stock Research AI</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <h1>📊 Portfolio</h1>
  <div class='meta'>
    {n_open} open · {n_closed} closed · generated {generated}
  </div>
</header>
<main>
  {summary}
  <section>
    <h2>Open Positions</h2>
    {main_tabs}
  </section>
  <section>
    <h2>Closed Positions</h2>
    {_render_closed(closed_rows)}
  </section>
  <section>
    <h2>Daily Equity (last 14 days)</h2>
    {_render_equity_tail(equity_rows, n=14)}
  </section>
</main>
</body>
</html>"""


def _render_error(msg: str) -> str:
    return f"""<!doctype html>
<html><head><meta charset='utf-8'><title>Portfolio · error</title>
<style>{_CSS}</style></head>
<body><header><h1>📊 Portfolio</h1></header>
<main><div class='error'>{html.escape(msg)}</div></main></body></html>"""


# --------------------------------------------------------------------------- #
# Route
# --------------------------------------------------------------------------- #

@router.get("/portfolio", response_class=HTMLResponse)
def portfolio_view():
    """Render ledger.xlsx as a self-contained HTML portfolio dashboard."""
    sheets = _load_sheets(LEDGER_PATH)
    if sheets is None:
        return HTMLResponse(
            _render_error(
                f"Ledger file not found at {LEDGER_PATH}. "
                "It is rewritten by the mark_to_market scheduler job — "
                "wait for the next tick or trigger one manually."
            ),
            status_code=404,
        )
    return HTMLResponse(_render_page(sheets))
