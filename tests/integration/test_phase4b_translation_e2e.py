"""End-to-end Phase 4b-i: equity signal → option proposal → approve → option
position → MTM → close at target."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.options.approval import approve_proposal
from src.options.chain_fetcher import OptionSnapshot
from src.options.ledger_helpers import OPTION_LOTS_PER_TRADE
from src.options.translation_job import option_translation_job
from src.notifier.jobs import mark_to_market_job

# NIFTY lot_size (50) × OPTION_LOTS_PER_TRADE. The latter defaults to 1 but is
# overridden to 2 in this repo's .env (aggressive sizing) — compute from the
# real runtime constant instead of hardcoding so the test is robust to that
# override rather than asserting a stale, environment-dependent literal.
_QTY = 50 * OPTION_LOTS_PER_TRADE


def _snap(premium: float) -> OptionSnapshot:
    # delta=None (and every other Greek field is optional/best-effort in real
    # payloads too) so compute_option_levels falls back to the flat 0.5/2.0
    # premium-ratio band — matching this test's original entry×2 target math
    # instead of pulling in unrelated Greek-aware level computation.
    return OptionSnapshot(
        premium=premium, underlying_spot=23042.50, iv=14.0, delta=0.5,
        gamma=None, theta=None, vega=None, oi=100000.0, volume=5000.0,
        bid=premium - 0.5, ask=premium + 0.5,
    )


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
    # NOTE: option_translation_job prices via get_option_snapshot (not the
    # thin get_option_premium wrapper) — mock the function actually called.
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(100.0))

    option_translation_job()

    # Verify: option BrainCall + pending TradeProposal created (translation
    # no longer opens a trade directly — approval does, at a fresh premium).
    opt_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(opt_calls) == 1
    oc = opt_calls[0]
    assert oc.option_underlying == "NIFTY"
    assert oc.option_type == "CE"
    assert oc.option_strike == 23050  # ATM rounded

    proposal = in_memory_db.query(TradeProposal).filter_by(
        call_id=oc.call_id).one()
    assert proposal.status == "pending"
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0

    # Approve at the same fresh premium (approval re-fetches its own snapshot).
    monkeypatch.setattr("src.options.approval.get_option_snapshot",
                        lambda u, s, e, t: _snap(100.0))
    result = approve_proposal(in_memory_db, proposal.proposal_id)
    assert result.ok is True

    opt_trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").all()
    assert len(opt_trades) == 1
    trade = opt_trades[0]
    assert trade.entry_price == 100.0
    assert trade.quantity == float(_QTY)  # NIFTY lot size × lots-per-trade

    # The target is delta-derived, not a flat multiple of entry — read it off
    # the trade and mark just above it so the target trigger fires.
    expected_target = trade.target_price
    assert expected_target > 100.0

    # Now: simulate the premium reaching the target → run MTM
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    # mark_to_market_job prices options via get_option_snapshot, not
    # get_option_premium — mock the function actually called.
    monkeypatch.setattr("src.notifier.jobs.get_option_snapshot",
                        lambda u, s, e, t: _snap(expected_target + 1.0))
    # yfinance must not be called for this option (NAV/MF path was removed
    # from jobs.py entirely in an earlier, unrelated commit — get_nav no
    # longer exists there, so that half of this guard is now moot).
    monkeypatch.setattr("src.notifier.jobs.get_close_price",
                        lambda t: (_ for _ in ()).throw(
                            AssertionError("yfinance called for option!")))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == pytest.approx(expected_target)  # closed AT target
    assert trade.realized_pnl_inr == pytest.approx(
        (expected_target - 100.0) * _QTY)

    # Excel written
    assert out.exists()
