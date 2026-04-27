"""End-to-end Phase 4b-i: equity signal → option position → MTM → close at target."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.translation_job import option_translation_job
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_equity_signal_translates_to_option_and_closes_at_target(
    in_memory_db, monkeypatch, tmp_path,
):
    # Seed a high-conviction equity BrainCall
    bc = BrainCall(
        call_id="eq-trigger", article_id="a-eq-trigger",
        ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="strong",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    in_memory_db.add(bc); in_memory_db.commit()

    expiry = date.today() + timedelta(days=4)  # next Thursday-ish

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23042.50)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: expiry)
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 100.0)

    option_translation_job()

    # Verify: option BrainCall + PaperTrade created
    opt_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(opt_calls) == 1
    oc = opt_calls[0]
    assert oc.option_underlying == "NIFTY"
    assert oc.option_type == "CE"
    assert oc.option_strike == 23050  # ATM rounded

    opt_trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").all()
    assert len(opt_trades) == 1
    trade = opt_trades[0]
    assert trade.entry_price == 100.0
    assert trade.quantity == 50.0  # NIFTY lot size

    # Now: simulate premium hitting +100% target → run MTM
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_option_premium",
                        lambda u, s, e, t: 215.0)  # > 200 (entry × 2)
    # yfinance and NAV must not be called for this option
    monkeypatch.setattr("src.notifier.jobs.get_close_price",
                        lambda t: (_ for _ in ()).throw(
                            AssertionError("yfinance called for option!")))
    monkeypatch.setattr("src.notifier.jobs.get_nav",
                        lambda code: (_ for _ in ()).throw(
                            AssertionError("get_nav called for option!")))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 200.0  # closed AT target (entry × 2)
    assert trade.realized_pnl_inr == pytest.approx((200.0 - 100.0) * 50)

    # Excel written
    assert out.exists()
