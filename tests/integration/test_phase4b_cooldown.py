"""Verify cooldown prevents duplicate (underlying, strike, expiry, CE/PE) positions."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.translation_job import option_translation_job


@pytest.mark.integration
def test_cooldown_blocks_duplicate_option_emission(
    in_memory_db, monkeypatch,
):
    """Two same-sector high-conv equity calls in same hour → only 1 option."""
    for i, ticker in enumerate(["TCS.NS", "INFY.NS"]):
        bc = BrainCall(
            call_id=f"eq-{i}", article_id=f"a-eq-{i}",
            ticker=ticker, direction="BUY",
            entry_price="x", entry_window="x",
            stop_loss=3700.0, target_price=3900.0,
            time_horizon_days=5, reasoning="r",
            tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
            ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
            thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
            sector="IT", generated_by="news_event", hour_bucket=12345,
            timestamp=datetime.utcnow(),
        )
        in_memory_db.add(bc)
    in_memory_db.commit()

    expiry = date.today() + timedelta(days=4)

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: expiry)
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 100.0)

    option_translation_job()

    # Both equity calls map to NIFTY ATM (same strike + expiry + CE)
    # Cooldown should block second emission
    opt_trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(opt_trades) == 1
