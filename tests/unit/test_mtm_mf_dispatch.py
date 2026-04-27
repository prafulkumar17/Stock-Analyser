"""Tests that mark_to_market_job uses NAV fetcher for MF trades."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.jobs import mark_to_market_job


def _seed_mf_trade(db, ticker="120323"):
    bc = BrainCall(
        call_id="c-mf", article_id="a-mf", ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", stop_loss=None, target_price=None,
        time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345, asset_class="mf",
    )
    db.add(bc); db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mf", ticker=ticker, direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow() + timedelta(days=90),
        opened_at=datetime.utcnow(), status="open",
        asset_class="mf", mf_scheme_code=ticker,
        mf_scheme_name="Test Fund",
    )
    db.add(t); db.commit()
    return t


def test_mtm_uses_nav_fetcher_for_mf(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_mf_trade(in_memory_db, ticker="120323")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # yfinance fetcher should NOT be called for MFs
    monkeypatch.setattr(
        "src.notifier.jobs.get_close_price",
        lambda t: (_ for _ in ()).throw(AssertionError("yfinance called for MF!")),
    )
    # NAV fetcher should be called instead
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: 40.50 if code == "120323" else None,
    )

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.current_price == 40.50
    # Profit since 40.50 > 38.42
    assert trade.unrealized_pnl_inr > 0


def test_mtm_uses_yfinance_for_equity(in_memory_db, monkeypatch, tmp_path):
    """Equity trades (asset_class='equity' default) still go through yfinance path."""
    bc = BrainCall(
        call_id="c-eq", article_id="a-eq", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        # asset_class defaults to "equity"
    )
    in_memory_db.add(bc); in_memory_db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-eq", ticker="TCS.NS", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
        expires_at=datetime.utcnow() + timedelta(days=5),
        opened_at=datetime.utcnow(), status="open",
        # asset_class defaults to "equity"
    )
    in_memory_db.add(t); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # NAV fetcher should NOT be called for equity
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: (_ for _ in ()).throw(AssertionError("get_nav called for equity!")),
    )
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3850.0)

    mark_to_market_job()

    in_memory_db.refresh(t)
    assert t.current_price == 3850.0
