"""Tests for email HTML/text rendering."""
import json
from datetime import datetime, date
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import (
    render_instant_call_email, render_daily_digest_email,
)


def _make_call(direction="BUY", ticker="IGL.NS", tier=1,
               conflict="Confirmed", conviction=0.85, sector="Energy"):
    return BrainCall(
        call_id="call-1", article_id="art-1", ticker=ticker, direction=direction,
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="PNG demand on crude spike.",
        tier_depth=tier, tier_conflict=conflict, conviction=conviction,
        ripple_chain_json=json.dumps([
            "Iran strikes oil tankers (event)",
            "Crude up (T1)",
            "PNG up (T2)",
        ]),
        source_news_json=json.dumps([
            {"title": "Iran strikes tankers", "url": "https://reuters.com/x",
             "source": "Reuters"}
        ]),
        per_asset_snapshot_json=json.dumps({
            "fundamental_score": 6.8, "technical_score": 7.1,
            "trend": "Bullish", "rsi": 58, "macd_signal": "Bullish crossover",
        }),
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
    )


def test_instant_call_subject_includes_key_fields():
    call = _make_call()
    subject, html, text = render_instant_call_email(call)
    assert "[BRAIN]" in subject
    assert "T1" in subject
    assert "Confirmed" in subject
    assert "BUY" in subject
    assert "IGL.NS" in subject
    assert "0.85" in subject
    assert "Energy" in subject


def test_instant_call_html_body_contains_all_sections():
    call = _make_call()
    _, html, _ = render_instant_call_email(call)
    assert "BUY" in html
    assert "IGL.NS" in html
    assert "PNG demand on crude spike" in html         # reasoning
    assert "Iran strikes oil tankers" in html          # ripple chain
    assert "Bullish crossover" in html                 # snapshot
    assert "Reuters" in html                           # source
    assert "https://reuters.com/x" in html             # source link
    # P&L levels
    assert "475-480" in html
    assert "462" in html
    assert "510" in html


def test_instant_call_plain_text_fallback_present():
    call = _make_call()
    _, _, text = render_instant_call_email(call)
    assert "BUY" in text
    assert "IGL.NS" in text
    # Plain text must NOT contain raw HTML tags
    assert "<table" not in text
    assert "<div" not in text


def test_instant_call_html_escapes_reasoning():
    """No XSS from reasoning text (LLM output) being injected verbatim."""
    call = _make_call()
    call.reasoning = "<script>alert('x')</script>"
    _, html, _ = render_instant_call_email(call)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_instant_call_color_coded_by_direction():
    buy_call = _make_call(direction="BUY")
    _, buy_html, _ = render_instant_call_email(buy_call)
    sell_call = _make_call(direction="SELL")
    _, sell_html, _ = render_instant_call_email(sell_call)
    # Green (#10b981 or similar) appears in BUY, red in SELL
    assert any(c in buy_html.lower() for c in ["#10b981", "green"])
    assert any(c in sell_html.lower() for c in ["#ef4444", "red"])


def test_daily_digest_subject_summary():
    calls = [_make_call(direction="BUY"), _make_call(direction="SELL")]
    closed_trades = []
    subject, _, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=calls, closed_trades=closed_trades,
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "[BRAIN]" in subject
    assert "Daily digest" in subject
    assert "2026-04-26" in subject
    assert "2 calls" in subject


def test_daily_digest_renders_per_cell_grid():
    """The 3x3 cell grid section should appear with counts."""
    calls = [_make_call(tier=1, conflict="Confirmed")] * 3 + \
            [_make_call(tier=2, conflict="News-only")] * 2
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=calls, closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "Tier 1" in html
    assert "Tier 2" in html
    assert "Confirmed" in html
    assert "News-only" in html


def test_daily_digest_handles_zero_calls_day():
    """Quiet days still produce a valid digest."""
    subject, html, text = render_daily_digest_email(
        digest_date=date(2026, 4, 26), calls=[], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0, realized_pnl_today=0.0,
        unrealized_pnl_total=0.0,
    )
    assert "0 calls" in subject
    assert "0" in html  # at-a-glance section still renders


def test_daily_digest_includes_sandbox_mirror_line_when_enabled(monkeypatch):
    from datetime import date as _date
    from src.notifier.email_templates import render_daily_digest_email

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    subject, html, text = render_daily_digest_email(
        digest_date=_date(2026, 5, 8),
        calls=[], closed_trades=[], open_positions=[],
        portfolio_equity=1_000_000, realized_pnl_today=0,
        unrealized_pnl_total=0,
        sandbox_mirror_stats={"sent": 5, "error": 1},
    )
    assert "Sandbox mirror: 5 sent, 1 errors" in text
    assert "Sandbox mirror: 5 sent, 1 errors" in html


def test_daily_digest_omits_sandbox_line_when_disabled(monkeypatch):
    from datetime import date as _date
    from src.notifier.email_templates import render_daily_digest_email

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")
    _subject, html, text = render_daily_digest_email(
        digest_date=_date(2026, 5, 8),
        calls=[], closed_trades=[], open_positions=[],
        portfolio_equity=1_000_000, realized_pnl_today=0,
        unrealized_pnl_total=0,
        sandbox_mirror_stats=None,
    )
    assert "Sandbox mirror" not in text
    assert "Sandbox mirror" not in html
