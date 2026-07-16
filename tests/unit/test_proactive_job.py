"""Tests for option_proactive_job (monthly straddles)."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
from src.options.chain_fetcher import OptionSnapshot
from src.options.proactive_job import option_proactive_job


def _snap(premium):
    if premium is None:
        return None
    return OptionSnapshot(
        premium=premium, underlying_spot=None,
        iv=None, delta=None, gamma=None, theta=None, vega=None,
        oi=None, volume=None, bid=None, ask=None,
    )


_DISABLED_REASON = (
    "Options disabled by strict trade_guard rule: proactive job emits "
    "BrainCalls with stop_loss=None/target_price=None. Re-enable when "
    "proactive_job sets explicit stop/target."
)


def test_proactive_emits_4_legs_for_2_underlyings(in_memory_db, monkeypatch):
    """One straddle per underlying × 2 underlyings = 4 PaperTrades."""
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_snapshot(u, s, e, t):
        return _snap({"CE": 200.0, "PE": 150.0}[t])

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        fake_snapshot)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(trades) == 4

    by_und = {(t.option_underlying, t.option_type): t for t in trades}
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


def test_proactive_skips_legs_already_open(in_memory_db, monkeypatch):
    """If CE leg already exists for this expiry, skip just that leg."""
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
                        lambda u, s, e, t: _snap(150.0))
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    # Should add 3 new legs: NIFTY PE, BANKNIFTY CE, BANKNIFTY PE
    new_trades = in_memory_db.query(PaperTrade).filter(
        PaperTrade.call_id != "pre-existing",
        PaperTrade.asset_class == "option",
    ).all()
    assert len(new_trades) == 3


def test_proactive_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(100.0))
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
                        lambda u, s, e, t: _snap(100.0))
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date.today() + timedelta(days=20))

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    # Only NIFTY's 2 legs (BankNIFTY skipped)
    assert len(trades) == 2
    underlyings = {t.option_underlying for t in trades}
    assert underlyings == {"NIFTY"}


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
                        lambda u, s, e, t: _snap(50.0))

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


def test_proactive_half_straddle_when_only_first_leg_fits(in_memory_db, monkeypatch):
    """First leg fits under cap, second leg breaches — exactly 1 leg opens for NIFTY."""
    from src.options import proactive_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
    from datetime import date
    from uuid import uuid4

    # NIFTY: premium=50, lot_size=50 → notional=2500 per leg
    # Pre-fill 200,000 - 2,500 = 197,500. First leg fits (200K), second breaches (202.5K).
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"] - 2500, entry_price=100.0,
        quantity=(CAPS["option"] - 2500) / 100.0, status="open", asset_class="option",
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
                        lambda u, s, e, t: _snap(50.0))

    proactive_job.option_proactive_job()

    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="option_proactive").all()
    assert len(proactive_calls) == 1, (
        f"expected exactly 1 leg (half-straddle), got {len(proactive_calls)} "
        f"with types {[c.option_type for c in proactive_calls]}"
    )

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    # Summary should report 1 leg for NIFTY
    assert "1 legs" in (last_run.summary or "")
