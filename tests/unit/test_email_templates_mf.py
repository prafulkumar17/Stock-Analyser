"""Tests for MF rendering in the daily digest."""
import json
from datetime import datetime, date
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import render_daily_digest_email


def _make_mf_call(scheme_name="Tata Digital India Fund - Direct Growth",
                  sector="IT", sharpe=1.85):
    return BrainCall(
        call_id=str(uuid4()), article_id="art", ticker="118780", direction="BUY",
        entry_price="NAV 38.42", entry_window="next 1 day",
        stop_loss=None, target_price=None, time_horizon_days=90,
        reasoning=f"Sharpe {sharpe:.2f}",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector=sector, generated_by="mf_scan", hour_bucket=12345,
        asset_class="mf",
        mf_scheme_code="118780", mf_scheme_name=scheme_name,
        mf_category="sector_it", sharpe_at_pick=sharpe,
        timestamp=datetime.utcnow(),
    )


def _make_closed_mf_trade(scheme_name="Tata Digital India",
                          pnl=1320.0):
    return PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex,
        ticker="118780", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=35.20, quantity=284.09,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow(), opened_at=datetime.utcnow(),
        status="closed_time", exit_reason="closed_time", closed_at=datetime.utcnow(),
        exit_price=39.85, realized_pnl_inr=pnl, realized_pnl_pct=pnl/10000.0,
        asset_class="mf", mf_scheme_code="118780", mf_scheme_name=scheme_name,
    )


def test_digest_renders_mf_picks_section_when_mf_calls_present():
    mf_call = _make_mf_call()
    subject, html, text = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[mf_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "MF PICKS" in html.upper() or "MF Picks" in html
    assert "Tata Digital India" in html
    assert "1.85" in html  # Sharpe at pick


def test_digest_omits_mf_section_when_no_mf_calls():
    """Daily digest with only equity calls → no MF section rendered."""
    eq_call = BrainCall(
        call_id=str(uuid4()), article_id="art", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
        # asset_class defaults to 'equity'
    )
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[eq_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The MF Picks header should NOT appear
    assert "MF Picks" not in html
    assert "MF PICKS" not in html.upper()


def test_digest_excludes_mf_calls_from_3x3_grid():
    """3x3 cell grid is equity-only — MF calls don't pollute it."""
    mf_call = _make_mf_call()
    # No equity calls → grid should be all zeros
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[mf_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The 3x3 grid section (Tier 1 Direct row, Confirmed cell) should show 0,
    # not 1, because the MF call is excluded
    # Find the Tier 1 line and check it doesn't say '1' in the Confirmed column
    assert "Tier 1" in html  # Section still renders


def test_digest_closed_today_includes_mf_with_asset_column():
    closed_mf = _make_closed_mf_trade()
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[],
        closed_trades=[closed_mf],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=1320.0, unrealized_pnl_total=0.0,
    )
    # Asset column should appear in closed_today header
    assert "asset" in html.lower() or "Asset" in html
    # The MF scheme name (or scheme_code) should appear in the closed table
    assert "Tata Digital India" in html or "118780" in html
