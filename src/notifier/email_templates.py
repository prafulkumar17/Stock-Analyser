"""
HTML + plain-text rendering for instant call emails and daily digests.

Both use inline-styled HTML (Gmail-friendly — no external CSS, no <style>
blocks in <head>; everything goes inline on the elements).

Public API:
    render_instant_call_email(call) -> (subject, html, text)
    render_daily_digest_email(digest_date, calls, closed_trades,
                              open_positions, portfolio_equity,
                              realized_pnl_today, unrealized_pnl_total)
        -> (subject, html, text)
"""
import json
from datetime import date, datetime
from html import escape
from typing import Iterable, Optional

from src.data.database import BrainCall, PaperTrade


# ---- Color palette (Gmail-safe inline styles) ----
COLOR_BUY = "#10b981"      # green
COLOR_SELL = "#ef4444"     # red
COLOR_REVERSE = "#f59e0b"  # orange
COLOR_NEUTRAL = "#6b7280"  # gray
COLOR_BG_GLASS = "#f9fafb"


def _direction_color(direction: str) -> str:
    return {
        "BUY": COLOR_BUY, "SELL": COLOR_SELL, "REVERSE": COLOR_REVERSE,
    }.get(direction, COLOR_NEUTRAL)


def _direction_emoji(direction: str) -> str:
    return {"BUY": "🟢", "SELL": "🔴", "REVERSE": "🟠"}.get(direction, "⚪")


# ============== INSTANT CALL EMAIL ==============

def render_instant_call_email(
    call: BrainCall, prefix: str = "[BRAIN]",
) -> tuple[str, str, str]:
    """Build (subject, html_body, text_body) for an instant call notification.

    ``prefix`` lets the caller distinguish notification tiers in the inbox:
    "[BRAIN]" for the strict path (T1/Confirmed/conv>=0.75) and "[BRAIN-soft]"
    for the lower-confidence soft-notify path (T1/News-only/conv>=0.80).
    """
    tier_str = f"T{call.tier_depth}"
    subject = (
        f"{prefix} {tier_str}/{call.tier_conflict} {call.direction} "
        f"{call.ticker} · {call.conviction:.2f} conv · {call.sector or 'Other'}"
    )

    color = _direction_color(call.direction)
    emoji = _direction_emoji(call.direction)

    ripple_chain = json.loads(call.ripple_chain_json or "[]")
    sources = json.loads(call.source_news_json or "[]")
    snapshot = json.loads(call.per_asset_snapshot_json or "{}")

    # Build sources HTML
    sources_html = "".join(
        f'<li>{escape(s.get("source", ""))}: '
        f'<a href="{escape(s.get("url", ""))}">{escape(s.get("title", ""))}</a></li>'
        for s in sources
    )
    ripple_html = "".join(
        f"<li>{escape(item)}</li>" for item in ripple_chain
    )

    html = f"""
    <html><body style="font-family: -apple-system, sans-serif; color: #111;
                       max-width: 640px;">
      <table style="border-collapse: collapse; width: 100%;
                    border: 1px solid #e5e7eb; border-radius: 8px;
                    overflow: hidden;">
        <tr><td style="background: {color}; color: white; padding: 16px;
                       font-size: 18px; font-weight: 600;">
          {emoji} {escape(call.direction)} {escape(call.ticker)}
          <span style="float: right; font-weight: normal;">
            Sector: {escape(call.sector or 'Other')}
          </span>
        </td></tr>
        <tr><td style="padding: 12px 16px; background: {COLOR_BG_GLASS};">
          <span style="background: #e0e7ff; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">Tier {call.tier_depth}</span>
          <span style="background: #d1fae5; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">{escape(call.tier_conflict)}</span>
          <span style="background: #fef3c7; padding: 2px 8px; border-radius: 4px;
                       font-size: 12px;">Conviction {call.conviction:.2f}</span>
        </td></tr>
        <tr><td style="padding: 16px;">
          <table style="width: 100%; border-collapse: collapse;">
            <tr>
              <td style="padding: 4px 0;"><b>Entry:</b></td>
              <td>{escape(call.entry_price or 'market')}</td>
              <td style="padding: 4px 0;"><b>Window:</b></td>
              <td>{escape(call.entry_window or '')}</td>
            </tr>
            <tr>
              <td style="padding: 4px 0;"><b>Stop loss:</b></td>
              <td>{call.stop_loss if call.stop_loss is not None else 'n/a'}</td>
              <td style="padding: 4px 0;"><b>Target:</b></td>
              <td>{call.target_price if call.target_price is not None else 'n/a'}</td>
            </tr>
            <tr>
              <td style="padding: 4px 0;"><b>Time horizon:</b></td>
              <td colspan="3">{call.time_horizon_days} days</td>
            </tr>
          </table>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Reasoning</h4>
          <p style="margin: 0;">{escape(call.reasoning or '')}</p>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Ripple chain</h4>
          <ul style="margin: 0; padding-left: 20px;">{ripple_html}</ul>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Snapshot at call time</h4>
          <p style="margin: 0; font-size: 13px;">
            Fundamental: {snapshot.get('fundamental_score', 'n/a')}/10 ·
            Technical: {snapshot.get('technical_score', 'n/a')}/10 ·
            Trend: {escape(str(snapshot.get('trend', 'n/a')))} ·
            RSI: {snapshot.get('rsi', 'n/a')} ·
            MACD: {escape(str(snapshot.get('macd_signal', 'n/a')))}
          </p>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Source articles</h4>
          <ul style="margin: 0; padding-left: 20px;">{sources_html}</ul>
        </td></tr>
        <tr><td style="padding: 8px 16px; background: #f3f4f6;
                       font-size: 11px; color: #6b7280;">
          Stock Brain — call_id: {call.call_id[:8]}
        </td></tr>
      </table>
    </body></html>
    """

    # Plain-text fallback
    sources_txt = "\n".join(
        f"  - {s.get('source', '')}: {s.get('title', '')} ({s.get('url', '')})"
        for s in sources
    )
    ripple_txt = "\n".join(f"  - {item}" for item in ripple_chain)
    text = f"""
{emoji} {call.direction} {call.ticker}    Sector: {call.sector or 'Other'}
Tier {call.tier_depth} · {call.tier_conflict} · Conviction {call.conviction:.2f}

Entry:        {call.entry_price or 'market'}    Window: {call.entry_window or ''}
Stop loss:    {call.stop_loss if call.stop_loss is not None else 'n/a'}
Target:       {call.target_price if call.target_price is not None else 'n/a'}
Time horizon: {call.time_horizon_days} days

Reasoning:
{call.reasoning or ''}

Ripple chain:
{ripple_txt}

Snapshot at call time:
  Fundamental: {snapshot.get('fundamental_score', 'n/a')}/10
  Technical:   {snapshot.get('technical_score', 'n/a')}/10
  Trend: {snapshot.get('trend', 'n/a')} · RSI: {snapshot.get('rsi', 'n/a')} · MACD: {snapshot.get('macd_signal', 'n/a')}

Source articles:
{sources_txt}

— Stock Brain (call_id: {call.call_id[:8]})
""".strip()

    return subject, html, text


# ============== THESIS RE-EVAL EMAIL ==============


_REEVAL_COLOR = {
    "EXIT":    "#ef4444",   # red
    "REVERSE": "#f59e0b",   # orange
}


def render_thesis_reeval_email(
    *,
    trade: PaperTrade,
    verdict: dict,
    action: str,
    new_trade: Optional[PaperTrade] = None,
) -> tuple[str, str, str]:
    """Build (subject, html, text) for an auto-close / auto-flip notification.

    action is "EXIT" or "REVERSE". new_trade is the freshly-opened flipped
    trade for REVERSE (None for EXIT). The email is informational — the close
    has already happened by the time this fires.
    """
    color = _REEVAL_COLOR.get(action, COLOR_NEUTRAL)
    subject = (
        f"[BRAIN-reeval] {action} {trade.direction} {trade.ticker} · "
        f"P&L {trade.realized_pnl_inr or 0:+,.0f} ₹"
    )

    changes = verdict.get("changes") or []
    changes_html = "".join(f"<li>{escape(str(c))}</li>" for c in changes)
    reasoning = escape(verdict.get("reasoning") or "")

    new_block_html = ""
    new_block_txt = ""
    if action == "REVERSE" and new_trade is not None:
        new_block_html = f"""
        <tr><td style="padding: 12px 16px; background: #fef3c7;
                       border-top: 1px solid #e5e7eb;">
          <b>New opposite-direction trade:</b><br>
          {escape(new_trade.direction)} {escape(new_trade.ticker)} ·
          Entry {new_trade.entry_price} ·
          Stop {new_trade.stop_loss if new_trade.stop_loss is not None else 'n/a'} ·
          Target {new_trade.target_price if new_trade.target_price is not None else 'n/a'}
        </td></tr>
        """
        new_block_txt = (
            f"\nNew opposite-direction trade:\n"
            f"  {new_trade.direction} {new_trade.ticker} @ {new_trade.entry_price}"
            f"  stop={new_trade.stop_loss}  target={new_trade.target_price}\n"
        )

    html = f"""
    <html><body style="font-family: -apple-system, sans-serif; color: #111;
                       max-width: 640px;">
      <table style="border-collapse: collapse; width: 100%;
                    border: 1px solid #e5e7eb; border-radius: 8px;
                    overflow: hidden;">
        <tr><td style="background: {color}; color: white; padding: 16px;
                       font-size: 18px; font-weight: 600;">
          {escape(action)} · {escape(trade.direction)} {escape(trade.ticker)}
          <span style="float: right; font-weight: normal;">
            P&amp;L {trade.realized_pnl_inr or 0:+,.0f} ₹
          </span>
        </td></tr>
        <tr><td style="padding: 16px;">
          <table style="width: 100%; border-collapse: collapse;">
            <tr><td><b>Entry:</b></td><td>{trade.entry_price}</td>
                <td><b>Exit:</b></td><td>{trade.exit_price}</td></tr>
            <tr><td><b>Updated conviction:</b></td>
                <td colspan="3">{verdict.get('updated_conviction', 'n/a')}</td></tr>
          </table>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">Reasoning</h4>
          <p style="margin: 0;">{reasoning}</p>
        </td></tr>
        <tr><td style="padding: 16px; border-top: 1px solid #e5e7eb;">
          <h4 style="margin: 0 0 8px;">What changed</h4>
          <ul style="margin: 0; padding-left: 20px;">{changes_html}</ul>
        </td></tr>
        {new_block_html}
        <tr><td style="padding: 8px 16px; background: #f3f4f6;
                       font-size: 11px; color: #6b7280;">
          Stock Brain — thesis_reeval · trade_id: {trade.trade_id[:8]}
        </td></tr>
      </table>
    </body></html>
    """

    changes_txt = "\n".join(f"  - {c}" for c in changes)
    text = f"""
{action} · {trade.direction} {trade.ticker}    P&L {trade.realized_pnl_inr or 0:+,.0f} ₹

Entry: {trade.entry_price}    Exit: {trade.exit_price}
Updated conviction: {verdict.get('updated_conviction', 'n/a')}

Reasoning:
{verdict.get('reasoning', '')}

What changed:
{changes_txt}
{new_block_txt}
— Stock Brain (trade_id: {trade.trade_id[:8]})
""".strip()

    return subject, html, text


# ============== DAILY DIGEST EMAIL ==============

def _build_cell_grid(calls: Iterable[BrainCall]) -> dict:
    """Count calls per (tier, conflict) cell. Returns dict[(tier, conflict)] = count."""
    grid: dict[tuple[int, str], int] = {}
    for c in calls:
        key = (c.tier_depth, c.tier_conflict)
        grid[key] = grid.get(key, 0) + 1
    return grid


def render_daily_digest_email(
    digest_date: date,
    calls: list[BrainCall],
    closed_trades: list[PaperTrade],
    open_positions: list[PaperTrade],
    portfolio_equity: float,
    realized_pnl_today: float,
    unrealized_pnl_total: float,
    sandbox_mirror_stats: Optional[dict] = None,
) -> tuple[str, str, str]:
    """Build (subject, html_body, text_body) for the daily digest."""
    n_calls = len(calls)
    n_buy = sum(1 for c in calls if c.direction == "BUY")
    n_sell = sum(1 for c in calls if c.direction == "SELL")
    n_reverse = sum(1 for c in calls if c.direction == "REVERSE")
    n_closed = len(closed_trades)
    equity_calls = [c for c in calls if (c.asset_class or "equity") == "equity"]
    mf_calls = [c for c in calls if c.asset_class == "mf"]
    option_calls = [c for c in calls if c.asset_class == "option"]
    n_mf = len(mf_calls)
    n_options = len(option_calls)
    n_options_translation = sum(1 for c in option_calls
                                if c.generated_by == "option_translation")
    n_options_proactive = n_options - n_options_translation

    subject = (
        f"[BRAIN] Daily digest · {digest_date.isoformat()} · "
        f"{n_calls} calls · {n_closed} closed · "
        f"P&L {realized_pnl_today:+,.0f} ₹"
    )

    # Sandbox mirror summary line (only when feature is enabled and stats provided)
    sandbox_line = ""
    if sandbox_mirror_stats is not None:
        sent = sandbox_mirror_stats.get("sent", 0)
        err = sandbox_mirror_stats.get("error", 0)
        sandbox_line = f"Sandbox mirror: {sent} sent, {err} errors"

    # Per-cell grid
    grid = _build_cell_grid(equity_calls)
    cell_rows_html = ""
    for tier_n, tier_label in [(1, "Tier 1 Direct"), (2, "Tier 2 Lateral"), (3, "Tier 3 Speculative")]:
        cells = [grid.get((tier_n, c), 0) for c in ("Confirmed", "News-only", "Conflicted")]
        cell_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{tier_label}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[0]}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[1]}</td>"
            f"<td style='padding: 4px 8px; text-align: center;'>{cells[2]}</td></tr>"
        )

    # MF Picks section (Friday only)
    mf_picks_html = ""
    if mf_calls:
        rows = ""
        for c in mf_calls:
            rows += (
                f"<tr><td style='padding: 4px 8px;'>{c.sector or ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.mf_scheme_name or c.mf_scheme_code or ''}</td>"
                f"<td style='padding: 4px 8px; text-align: right;'>"
                f"{(c.sharpe_at_pick or 0):.2f}</td>"
                f"<td style='padding: 4px 8px; color: #6b7280;'>"
                f"{c.mf_category or ''}</td></tr>"
            )
        mf_picks_html = f"""
      <h3>MF Picks This Week</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Sector</th>
          <th style="padding: 4px 8px;">Scheme</th>
          <th style="padding: 4px 8px;">Sharpe (1y)</th>
          <th style="padding: 4px 8px;">Category</th>
        </tr>
        {rows}
      </table>
"""

    # Phase 4b-i — Options Today section
    options_today_html = ""
    if option_calls:
        rows = ""
        for c in option_calls:
            source_label = ("translation" if c.generated_by == "option_translation"
                            else "proactive")
            sector_or_straddle = (c.sector or "—") if source_label == "translation" \
                else f"straddle {c.straddle_id[:6] if c.straddle_id else '—'}"
            rows += (
                f"<tr><td style='padding: 4px 8px;'>{c.option_underlying}</td>"
                f"<td style='padding: 4px 8px;'>{int(c.option_strike or 0)}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_type}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_expiry.isoformat() if c.option_expiry else ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.entry_price or ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_lots} × {c.option_lot_size}</td>"
                f"<td style='padding: 4px 8px; color: #6b7280;'>"
                f"{source_label} ({sector_or_straddle})</td></tr>"
            )
        options_today_html = f"""
      <h3>Options Today</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Underlying</th>
          <th style="padding: 4px 8px;">Strike</th>
          <th style="padding: 4px 8px;">Type</th>
          <th style="padding: 4px 8px;">Expiry</th>
          <th style="padding: 4px 8px;">Premium</th>
          <th style="padding: 4px 8px;">Lots</th>
          <th style="padding: 4px 8px;">Source</th>
        </tr>
        {rows}
      </table>
"""

    # Closed trades summary
    closed_rows_html = ""
    for t in closed_trades:
        pnl_color = COLOR_BUY if (t.realized_pnl_inr or 0) >= 0 else COLOR_SELL
        if (t.asset_class or "equity") == "option":
            asset_label = "option"
            ticker_display = t.ticker  # synthetic option ID
        elif (t.asset_class or "equity") == "mf":
            asset_label = "mf"
            ticker_display = t.mf_scheme_name or t.ticker
        else:
            asset_label = "stock"
            ticker_display = t.ticker
        closed_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{escape(asset_label)}</td>"
            f"<td style='padding: 4px 8px;'>{escape(ticker_display)}</td>"
            f"<td style='padding: 4px 8px;'>{escape(t.direction)}</td>"
            f"<td style='padding: 4px 8px; text-align: right;'>{t.entry_price:.2f}</td>"
            f"<td style='padding: 4px 8px; text-align: right;'>{t.exit_price:.2f}</td>"
            f"<td style='padding: 4px 8px; text-align: right; color: {pnl_color};'>"
            f"{t.realized_pnl_pct:+.2%}</td>"
            f"<td style='padding: 4px 8px; text-align: right; color: {pnl_color};'>"
            f"{t.realized_pnl_inr:+,.0f} ₹</td>"
            f"<td style='padding: 4px 8px; color: #6b7280;'>{escape(t.exit_reason or '')}</td>"
            f"</tr>"
        )

    html = f"""
    <html><body style="font-family: -apple-system, sans-serif; color: #111;
                       max-width: 720px;">
      <h2 style="margin: 0 0 16px;">Stock Brain — Daily Digest</h2>
      <p style="color: #6b7280; margin: 0 0 24px;">{digest_date.strftime('%a %d %b %Y')}</p>

      <h3>Today at a glance</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px;">
        <tr><td style="padding: 4px 16px 4px 0;">Calls emitted today:</td>
            <td><b>{n_calls}</b> ({n_buy} BUY · {n_sell} SELL · {n_reverse} REVERSE)</td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Pseudo-trades closed today:</td>
            <td><b>{n_closed}</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Realized P&L today:</td>
            <td style="color: {COLOR_BUY if realized_pnl_today >= 0 else COLOR_SELL};">
              <b>{realized_pnl_today:+,.0f} ₹</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Unrealized P&L on opens:</td>
            <td style="color: {COLOR_BUY if unrealized_pnl_total >= 0 else COLOR_SELL};">
              <b>{unrealized_pnl_total:+,.0f} ₹</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Portfolio equity:</td>
            <td><b>{portfolio_equity:,.0f} ₹</b></td></tr>
        <tr><td style="padding: 4px 16px 4px 0;">Options opened today:</td>
            <td><b>{n_options}</b> ({n_options_translation} translation · {n_options_proactive} proactive)</td></tr>
      </table>
      {f'<p style="margin: 0 0 16px; font-size: 13px; color: #6b7280;">{sandbox_line}</p>' if sandbox_line else ""}

      {mf_picks_html}
      {options_today_html}
      <h3>Calls by cell (today)</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px;">
        <tr><th></th><th style="padding: 4px 8px;">Confirmed</th>
            <th style="padding: 4px 8px;">News-only</th>
            <th style="padding: 4px 8px;">Conflicted</th></tr>
        {cell_rows_html}
      </table>

      <h3>Closed today</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Asset</th>
          <th style="padding: 4px 8px;">Ticker</th>
          <th style="padding: 4px 8px;">Dir</th>
          <th style="padding: 4px 8px;">Entry</th>
          <th style="padding: 4px 8px;">Exit</th>
          <th style="padding: 4px 8px;">P&L %</th>
          <th style="padding: 4px 8px;">P&L ₹</th>
          <th style="padding: 4px 8px;">Reason</th>
        </tr>
        {closed_rows_html or "<tr><td colspan='8' style='padding: 8px; color: #6b7280;'>None.</td></tr>"}
      </table>

      <p style="font-size: 11px; color: #6b7280; margin-top: 24px;">
        Full ledger: ./ledger.xlsx (6 sheets) · Run log: GET /scheduler/runs
      </p>
    </body></html>
    """

    # Plain-text fallback
    cell_lines = []
    for tier_n, tier_label in [(1, "Tier 1 Direct"), (2, "Tier 2 Lateral"), (3, "Tier 3 Speculative")]:
        cells = [grid.get((tier_n, c), 0) for c in ("Confirmed", "News-only", "Conflicted")]
        cell_lines.append(f"  {tier_label:<22} {cells[0]:>3} {cells[1]:>3} {cells[2]:>3}")
    cell_grid_txt = "\n".join(cell_lines)

    closed_txt = "\n".join(
        f"  {t.ticker:<12} {t.direction:<5} {t.entry_price:>8.2f} -> "
        f"{t.exit_price:>8.2f} {t.realized_pnl_pct:+7.2%} {t.realized_pnl_inr:+8,.0f} ₹  "
        f"{t.exit_reason or ''}"
        for t in closed_trades
    )

    text = f"""
Stock Brain — Daily Digest                {digest_date.strftime('%a %d %b %Y')}
================================================================

TODAY AT A GLANCE
  Calls emitted today:      {n_calls} ({n_buy} BUY · {n_sell} SELL · {n_reverse} REVERSE)
  Pseudo-trades closed:     {n_closed}
  Realized P&L today:       {realized_pnl_today:+,.0f} ₹
  Unrealized P&L on opens:  {unrealized_pnl_total:+,.0f} ₹
  Portfolio equity:         {portfolio_equity:,.0f} ₹
{"  " + sandbox_line if sandbox_line else ""}
CALLS BY CELL (today)
                         Confirmed  News-only  Conflicted
{cell_grid_txt}

CLOSED TODAY
{closed_txt or '  None.'}

================================================================
Full ledger: ./ledger.xlsx
""".strip()

    return subject, html, text
