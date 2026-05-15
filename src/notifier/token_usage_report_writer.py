"""
5-sheet openpyxl workbook for daily LLM token usage reporting.

Sheets:
  1. Call Log          — every call chronological
  2. Trade Attribution — calls grouped by signal_timestamp + ticker
  3. Analysis Runs     — all calls grouped by ticker + run (includes HOLDs)
  4. Agent Summary     — totals per agent
  5. Daily Totals      — totals per provider + grand total

Atomic write: tmp -> os.replace() so the file is never half-written.
Timestamps displayed in IST (UTC+5:30).
"""
import os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

IST = timezone(timedelta(hours=5, minutes=30))

HEADER_FILL = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF")
ALT_FILL = PatternFill(start_color="EBF3FB", end_color="EBF3FB", fill_type="solid")
BOLD = Font(bold=True)
SUBTOTAL_FILL = PatternFill(start_color="D6E4F0", end_color="D6E4F0", fill_type="solid")
GRAND_FILL = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
GRAND_FONT = Font(bold=True, color="FFFFFF")


def _ist(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def _fmt_cost(v: float) -> str:
    return f"${v:.6f}"


def _apply_header(ws, headers: list[str]) -> None:
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"


def _autofit(ws) -> None:
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)


def _write_call_log(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Call Log")
    headers = [
        "Time (IST)", "Agent", "Purpose", "Ticker", "Asset Class",
        "Provider", "Model", "Prompt Tokens", "Completion Tokens", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)
    for i, row in enumerate(sorted(rows, key=lambda r: r.created_at), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [
            _ist(row.created_at), row.agent_name, row.call_purpose,
            row.ticker or "", row.asset_class or "",
            row.provider, row.model,
            row.prompt_tokens, row.completion_tokens, row.total_tokens,
            _fmt_cost(row.cost_usd),
        ]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=col, value=v)
            if fill:
                cell.fill = fill
    _autofit(ws)


def _write_grouped_sheet(wb: Workbook, sheet_name: str, rows: list,
                         group_key_fn) -> None:
    ws = wb.create_sheet(sheet_name)
    headers = [
        "Signal/Run Time (IST)", "Ticker", "Asset Class",
        "Agent", "Purpose", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)

    groups: dict[tuple, list] = defaultdict(list)
    for row in rows:
        groups[group_key_fn(row)].append(row)

    current_row = 2
    for key in sorted(groups):
        group_rows = sorted(groups[key], key=lambda r: r.created_at)
        signal_time, ticker, asset_class = key[0], key[1], key[2]

        for i, row in enumerate(group_rows):
            fill = ALT_FILL if i % 2 == 0 else None
            vals = [
                _ist(signal_time) if i == 0 else "",
                ticker if i == 0 else "",
                asset_class if i == 0 else "",
                row.agent_name, row.call_purpose,
                row.total_tokens, _fmt_cost(row.cost_usd),
            ]
            for col, v in enumerate(vals, 1):
                cell = ws.cell(row=current_row, column=col, value=v)
                if fill:
                    cell.fill = fill
            current_row += 1

        # Subtotal row
        group_tokens = sum(r.total_tokens for r in group_rows)
        group_cost = sum(r.cost_usd for r in group_rows)
        subtotal_vals = ["", "", "", "SUBTOTAL", "", group_tokens, _fmt_cost(group_cost)]
        for col, v in enumerate(subtotal_vals, 1):
            cell = ws.cell(row=current_row, column=col, value=v)
            cell.fill = SUBTOTAL_FILL
            cell.font = BOLD
        current_row += 1

    _autofit(ws)


def _trade_key(row):
    ts = row.signal_timestamp or row.created_at
    return (ts, row.ticker or "", row.asset_class or "")


def _run_key(row):
    ts = row.signal_timestamp or row.created_at.replace(second=0, microsecond=0)
    return (ts, row.ticker or "", row.asset_class or "")


def _write_agent_summary(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Agent Summary")
    headers = [
        "Agent", "Calls", "Prompt Tokens", "Completion Tokens", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)

    agents: dict[str, dict] = defaultdict(
        lambda: {"calls": 0, "prompt": 0, "completion": 0, "total": 0, "cost": 0.0}
    )
    for row in rows:
        a = agents[row.agent_name]
        a["calls"] += 1
        a["prompt"] += row.prompt_tokens
        a["completion"] += row.completion_tokens
        a["total"] += row.total_tokens
        a["cost"] += row.cost_usd

    for i, (agent, stats) in enumerate(sorted(agents.items()), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [
            agent, stats["calls"], stats["prompt"],
            stats["completion"], stats["total"], _fmt_cost(stats["cost"]),
        ]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=col, value=v)
            if fill:
                cell.fill = fill
    _autofit(ws)


def _write_daily_totals(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Daily Totals")
    headers = ["Provider", "Calls", "Total Tokens", "Cost (USD)"]
    _apply_header(ws, headers)

    providers: dict[str, dict] = defaultdict(lambda: {"calls": 0, "total": 0, "cost": 0.0})
    for row in rows:
        p = providers[row.provider]
        p["calls"] += 1
        p["total"] += row.total_tokens
        p["cost"] += row.cost_usd

    current_row = 2
    for i, (provider, stats) in enumerate(sorted(providers.items()), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [provider, stats["calls"], stats["total"], _fmt_cost(stats["cost"])]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=current_row, column=col, value=v)
            if fill:
                cell.fill = fill
        current_row += 1

    # Grand total row
    grand_vals = [
        "GRAND TOTAL",
        sum(s["calls"] for s in providers.values()),
        sum(s["total"] for s in providers.values()),
        _fmt_cost(sum(s["cost"] for s in providers.values())),
    ]
    for col, v in enumerate(grand_vals, 1):
        cell = ws.cell(row=current_row, column=col, value=v)
        cell.fill = GRAND_FILL
        cell.font = GRAND_FONT
    _autofit(ws)


def write_token_usage_report(rows: list, output_path: str) -> None:
    """Build the 5-sheet workbook in memory then atomically replace output_path."""
    wb = Workbook()
    wb.remove(wb.active)

    _write_call_log(wb, rows)
    _write_grouped_sheet(wb, "Trade Attribution", rows, _trade_key)
    _write_grouped_sheet(wb, "Analysis Runs", rows, _run_key)
    _write_agent_summary(wb, rows)
    _write_daily_totals(wb, rows)

    tmp = output_path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, output_path)
