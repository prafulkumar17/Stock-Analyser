"""Tests for mark_to_market option dispatch + instant_email criteria refinement."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, EmailLog
from src.notifier.jobs import mark_to_market_job, instant_emit_job
from src.options.chain_fetcher import OptionSnapshot


def _snap(premium):
    if premium is None:
        return None
    return OptionSnapshot(
        premium=premium, underlying_spot=None,
        iv=None, delta=None, gamma=None, theta=None, vega=None,
        oi=None, volume=None, bid=None, ask=None,
    )


def _seed_call_and_option_trade(db):
    expiry = date.today() + timedelta(days=10)
    bc = BrainCall(
        call_id="c-mtm-opt", article_id="a-mtm-opt",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(bc); db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mtm-opt",
        ticker=bc.ticker, direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="option_translation",
        notional_inr=100*50, entry_price=100.0, quantity=50.0,
        stop_loss=None, target_price=None, time_horizon_days=10,
        expires_at=datetime.combine(expiry - timedelta(days=1), datetime.min.time()),
        opened_at=datetime.utcnow(), status="open",
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(t); db.commit()
    return t


def test_mtm_uses_chain_fetcher_for_option(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_option_trade(in_memory_db)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # yfinance must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_close_price",
        lambda t: (_ for _ in ()).throw(AssertionError("yfinance called for option!")),
    )
    # NAV fetcher must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: (_ for _ in ()).throw(AssertionError("get_nav called for option!")),
    )
    # Option chain fetcher should be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_option_snapshot",
        lambda u, s, e, t: _snap(130.0),
    )

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.current_price == 130.0
    assert trade.unrealized_pnl_inr > 0  # 130 > 100 entry on BUY


def test_instant_email_skipped_for_option_calls(in_memory_db, monkeypatch):
    """asset_class='option' calls do NOT trigger instant emails."""
    expiry = date.today() + timedelta(days=10)
    bc = BrainCall(
        call_id="opt-call-no-email",
        article_id="option-translate-source-1",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",  # KEY
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    in_memory_db.add(bc); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    # SMTP must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.send_html_email",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("send_html_email called for option call!")),
    )

    instant_emit_job()

    # No instant email logged for the option call
    emails = in_memory_db.query(EmailLog).filter_by(
        related_call_id="opt-call-no-email").all()
    assert len(emails) == 0
