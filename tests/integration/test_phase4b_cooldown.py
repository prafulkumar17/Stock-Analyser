"""Verify cooldown prevents duplicate (underlying, strike, expiry, CE/PE)
proposals — and that approving the surviving proposal opens exactly one trade."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.options.approval import approve_proposal
from src.options.chain_fetcher import OptionSnapshot
from src.options.translation_job import option_translation_job


@pytest.mark.integration
def test_cooldown_blocks_duplicate_option_emission(
    in_memory_db, monkeypatch,
):
    """Two same-sector high-conv equity calls in same hour → only 1 option
    proposal (cooldown checks pending proposals as well as open trades), and
    only 1 option trade after approval."""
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

    def fake_snapshot(u, s, e, t):
        return OptionSnapshot(
            premium=100.0, underlying_spot=23000.0, iv=None, delta=None,
            gamma=None, theta=None, vega=None, oi=None, volume=None,
            bid=None, ask=None,
        )

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: expiry)
    # option_translation_job prices via get_option_snapshot (not the thin
    # get_option_premium wrapper) — mock the function actually called.
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        fake_snapshot)

    option_translation_job()

    # Both equity calls map to NIFTY ATM (same strike + expiry + CE).
    # Cooldown blocks the second at proposal-creation time (the pending
    # proposal from the first call is enough to trigger _has_open_option).
    opt_calls = in_memory_db.query(BrainCall).filter_by(asset_class="option").all()
    assert len(opt_calls) == 1

    proposals = in_memory_db.query(TradeProposal).filter_by(asset_class="option").all()
    assert len(proposals) == 1
    assert proposals[0].status == "pending"

    # Approving the surviving proposal opens exactly one option trade —
    # proves the cooldown dedup carries through to the open-trade end state.
    monkeypatch.setattr("src.options.approval.get_option_snapshot", fake_snapshot)
    result = approve_proposal(in_memory_db, proposals[0].proposal_id)
    assert result.ok is True

    opt_trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(opt_trades) == 1
