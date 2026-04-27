"""Verify MF position closes after 90-day expiry via mark_to_market_job."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_mf_position_closes_at_expiry(in_memory_db, monkeypatch, tmp_path):
    # Seed a brain_call + paper_trade with expires_at in the past
    bc = BrainCall(
        call_id="c-mf-expired", article_id="a-mf-expired",
        ticker="118780", direction="BUY",
        entry_price="NAV 35.20", entry_window="now",
        stop_loss=None, target_price=None, time_horizon_days=90,
        reasoning="r", tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345,
        asset_class="mf", mf_scheme_code="118780",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        sharpe_at_pick=1.85,
    )
    in_memory_db.add(bc); in_memory_db.commit()

    trade = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mf-expired",
        ticker="118780", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=35.20, quantity=284.09,
        stop_loss=None, target_price=None, time_horizon_days=90,
        opened_at=datetime.utcnow() - timedelta(days=91),
        expires_at=datetime.utcnow() - timedelta(days=1),  # expired yesterday
        status="open",
        asset_class="mf", mf_scheme_code="118780",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
    )
    in_memory_db.add(trade); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH",
                        str(tmp_path / "ledger.xlsx"))
    monkeypatch.setattr("src.notifier.jobs.get_nav", lambda code: 39.85)

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_time"
    assert trade.exit_reason == "closed_time"
    assert trade.exit_price == 39.85
    # P&L = (39.85 − 35.20) * 284.09 ≈ 1320
    assert trade.realized_pnl_inr is not None
    assert trade.realized_pnl_inr > 1300
