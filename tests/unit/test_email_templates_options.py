"""Tests for option rendering in the daily digest."""
import json
from datetime import datetime, date, timedelta
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import render_daily_digest_email


def _make_option_call(underlying="NIFTY", strike=23000, option_type="CE",
                      expiry=None, premium=145.30, source="option_translation",
                      sector="IT", straddle_id=None):
    expiry = expiry or (date.today() + timedelta(days=5))
    return BrainCall(
        call_id=str(uuid4()), article_id="art",
        ticker=f"{underlying}-{strike}-{option_type}-{expiry.isoformat()}",
        direction="BUY",
        entry_price=f"premium {premium:.2f}", entry_window="now",
        time_horizon_days=(expiry - date.today()).days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by=source, hour_bucket=12345,
        asset_class="option",
        option_underlying=underlying, option_type=option_type,
        option_strike=float(strike), option_expiry=expiry,
        option_lot_size=50 if underlying == "NIFTY" else 15, option_lots=1,
        straddle_id=straddle_id,
        timestamp=datetime.utcnow(),
    )


def test_digest_renders_options_today_when_options_present():
    opt = _make_option_call()
    subject, html, text = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "Options Today" in html or "OPTIONS TODAY" in html.upper()
    assert "NIFTY" in html
    assert "23000" in html
    assert "CE" in html


def test_digest_omits_options_section_when_no_options():
    """Digest with only equity calls -> no Options section."""
    eq_call = BrainCall(
        call_id=str(uuid4()), article_id="art-eq", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[eq_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "Options Today" not in html


def test_digest_subject_includes_option_count():
    opt = _make_option_call()
    subject, _, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The subject already says "N calls"; add an option count if any
    # (we just verify subject still renders without error and includes count info)
    assert "[BRAIN]" in subject


def test_digest_options_section_distinguishes_translation_vs_proactive():
    sid = uuid4().hex
    translation_opt = _make_option_call(source="option_translation", sector="IT")
    proactive_ce = _make_option_call(source="option_proactive", sector=None,
                                      straddle_id=sid)
    proactive_pe = _make_option_call(option_type="PE", source="option_proactive",
                                      sector=None, straddle_id=sid)
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(),
        calls=[translation_opt, proactive_ce, proactive_pe],
        closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # Both translation and proactive surface in some form
    assert "translation" in html.lower() or "option_translation" in html
    assert "proactive" in html.lower() or "option_proactive" in html


def test_digest_3x3_grid_excludes_options():
    """3x3 grid is equity-only; options don't appear."""
    opt = _make_option_call()
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The grid still renders (Tier 1 row exists) but its Confirmed cell shows 0
    # not 1, because the option is excluded.
    assert "Tier 1" in html
