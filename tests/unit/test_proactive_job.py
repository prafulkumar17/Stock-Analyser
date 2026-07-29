"""Tests for option_proactive_job (monthly straddles)."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun, TradeProposal
from src.options.chain_fetcher import OptionSnapshot
from src.options.proactive_job import option_proactive_job


def _snap(premium, spot=None, option_type="CE"):
    """Stub OptionSnapshot for a tradeable ATM leg.

    Callers pass the strike as `spot`: it is the ATM rounding of the mocked
    underlying spot, so the leg stays within one strike interval of the
    reference spot and carries zero intrinsic — validate_option_leg accepts it.
    A real delta is required; legs without Greeks are rejected as illiquid.
    """
    if premium is None:
        return None
    return OptionSnapshot(
        premium=premium, underlying_spot=spot,
        iv=12.0, delta=0.5 if option_type == "CE" else -0.5,
        gamma=None, theta=None, vega=None,
        oi=None, volume=None, bid=None, ask=None,
    )


_DISABLED_REASON = (
    "Options disabled by strict trade_guard rule: proactive job emits "
    "BrainCalls with stop_loss=None/target_price=None. Re-enable when "
    "proactive_job sets explicit stop/target."
)


def test_proactive_emits_4_legs_for_2_underlyings(in_memory_db, monkeypatch):
    """One straddle per underlying × 2 underlyings = 4 pending TradeProposals."""
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_snapshot(u, s, e, t):
        return _snap({"CE": 200.0, "PE": 150.0}[t], s, t)

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        fake_snapshot)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    # Each leg is a synthetic option BrainCall (levels/meta live here) with a
    # pending TradeProposal — approval, not this job, opens the PaperTrade.
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option", generated_by="option_proactive").all()
    assert len(option_calls) == 4
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0

    by_und = {(c.option_underlying, c.option_type): c for c in option_calls}
    assert ("NIFTY", "CE") in by_und
    assert ("NIFTY", "PE") in by_und
    assert ("BANKNIFTY", "CE") in by_und
    assert ("BANKNIFTY", "PE") in by_und

    # Each pair shares a straddle_id
    nifty_sids = {by_und[("NIFTY", "CE")].straddle_id,
                  by_und[("NIFTY", "PE")].straddle_id}
    assert len(nifty_sids) == 1   # both legs same straddle_id
    bn_sids = {by_und[("BANKNIFTY", "CE")].straddle_id,
               by_und[("BANKNIFTY", "PE")].straddle_id}
    assert len(bn_sids) == 1
    assert nifty_sids != bn_sids   # different straddles

    proposals = in_memory_db.query(TradeProposal).filter(
        TradeProposal.call_id.in_([c.call_id for c in option_calls])).all()
    assert len(proposals) == 4
    assert all(p.status == "pending" for p in proposals)


def test_proactive_skips_legs_already_open(in_memory_db, monkeypatch):
    """If CE leg already has an open trade for this expiry, skip just that leg."""
    expiry = date.today() + timedelta(days=20)
    # Pre-seed an open NIFTY CE
    bc = BrainCall(
        call_id="pre-existing", article_id="pre",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=20, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=None, generated_by="option_proactive", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    in_memory_db.add(bc); in_memory_db.commit()
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id="pre-existing", ticker=bc.ticker,
        direction="BUY", sector=None, tier=1, conflict_bucket="Confirmed",
        generated_by="option_proactive", notional_inr=200*50,
        entry_price=200.0, quantity=50.0,
        time_horizon_days=20,
        expires_at=datetime.utcnow() + timedelta(days=20),
        opened_at=datetime.utcnow(), status="open",
        asset_class="option", option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    ))
    in_memory_db.commit()

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u])
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(150.0, s, t))
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    # Should propose 3 new legs: NIFTY PE, BANKNIFTY CE, BANKNIFTY PE
    new_calls = in_memory_db.query(BrainCall).filter(
        BrainCall.call_id != "pre-existing",
        BrainCall.asset_class == "option",
    ).all()
    assert len(new_calls) == 3
    new_proposals = in_memory_db.query(TradeProposal).filter(
        TradeProposal.call_id.in_([c.call_id for c in new_calls])).all()
    assert len(new_proposals) == 3
    assert all(p.status == "pending" for p in new_proposals)


def test_proactive_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(100.0, s, t))
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date.today() + timedelta(days=20))

    option_proactive_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="option_proactive").all()
    assert len(runs) == 1
    assert runs[0].status == "success"


def test_proactive_skips_underlying_when_no_spot(in_memory_db, monkeypatch):
    """If NSE chain is unreachable for an underlying, skip it gracefully."""
    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    # NIFTY OK, BankNIFTY broken
    monkeypatch.setattr(
        "src.options.proactive_job.get_underlying_spot",
        lambda u: 23000.0 if u == "NIFTY" else None,
    )
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(100.0, s, t))
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date.today() + timedelta(days=20))

    option_proactive_job()

    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option", generated_by="option_proactive").all()
    # Only NIFTY's 2 legs (BankNIFTY skipped)
    assert len(option_calls) == 2
    underlyings = {c.option_underlying for c in option_calls}
    assert underlyings == {"NIFTY"}
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0


def test_proactive_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """When option exposure is at cap, no new straddle legs open."""
    from src.options import proactive_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
    from datetime import date
    from uuid import uuid4

    # Pre-fill option exposure to exact cap
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="NIFTY", option_strike=24500.0,
        option_expiry=date(2026, 4, 30), option_type="CE",
    ))
    in_memory_db.commit()

    monkeypatch.setattr(proactive_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 24500.0 if u == "NIFTY" else 52000.0)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date(2026, 5, 28))
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(50.0, s, t))

    proactive_job.option_proactive_job()

    # No new option BrainCalls (still just the pre-fill PaperTrade, no proactive calls)
    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="option_proactive").all()
    assert len(proactive_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    # Per-leg `0 legs` summary should appear for both underlyings
    assert "0 legs" in (last_run.summary or "")


def test_proactive_both_legs_proposed_when_cap_has_room_for_only_one(
    in_memory_db, monkeypatch,
):
    """Both legs get PROPOSED even though only one leg's worth of notional
    cap headroom remains.

    Previously (pre-C4) this scenario opened exactly 1 leg: the first leg's
    `open_option_trade` call added its notional to `current_exposure`
    immediately, so the second leg's `can_open` check saw the (now full) cap
    and was skipped. Under propose->approve, `_emit_leg` only creates a
    TradeProposal — no PaperTrade, no notional added to `current_exposure` —
    so the second leg's `can_open` check still sees the SAME pre-fill
    exposure as the first leg and also passes. The per-asset-class notional
    cap (`can_open`) is a pre-emit guard against already-OPEN exposure; the
    real gate against over-committing capital across multiple pending
    proposals is the global MAX_OPEN_TRADES count cap enforced at approval
    (src/options/approval.py) — approving both legs one at a time will still
    correctly stop once the 10-open-trade cap is hit.
    """
    from src.options import proactive_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun, TradeProposal
    from datetime import date
    from uuid import uuid4

    # NIFTY: premium=50, lot_size=50, lots=OPTION_LOTS_PER_TRADE → notional per leg.
    # Pre-fill exactly one leg's worth of headroom under the option cap.
    from src.options.ledger_helpers import OPTION_LOTS_PER_TRADE
    leg_notional = 50 * 50 * OPTION_LOTS_PER_TRADE
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"] - leg_notional, entry_price=100.0,
        quantity=(CAPS["option"] - leg_notional) / 100.0, status="open", asset_class="option",
        option_underlying="NIFTY", option_strike=20000.0,  # different strike → cooldown ok
        option_expiry=date(2026, 4, 30), option_type="CE",
    ))
    in_memory_db.commit()

    # Patch get_underlying_spot to return None for BANKNIFTY so it skips,
    # isolating the test to NIFTY only.
    monkeypatch.setattr(proactive_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 24500.0 if u == "NIFTY" else None)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date(2026, 4, 30))
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(50.0, s, t))

    proactive_job.option_proactive_job()

    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="option_proactive").all()
    assert len(proactive_calls) == 2, (
        f"expected both legs proposed (cap only blocks realized/open exposure), "
        f"got {len(proactive_calls)} with types {[c.option_type for c in proactive_calls]}"
    )
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option",
                                                     option_underlying="NIFTY",
                                                     option_strike=24500.0).count() == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "2 legs" in (last_run.summary or "")
