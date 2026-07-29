"""Tests for option_translation_job."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun, TradeProposal
from src.options.chain_fetcher import OptionSnapshot
from src.options.translation_job import option_translation_job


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


def _seed_eq_call(db, *, call_id, sector="IT", direction="BUY",
                  conv=0.85, tier=1, conflict="Confirmed",
                  time_horizon=5, ticker="TCS.NS"):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=time_horizon, reasoning="r",
        tier_depth=tier, tier_conflict=conflict, conviction=conv,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
        # asset_class defaults to 'equity'
    )
    db.add(c); db.commit()
    return c


def test_translation_emits_option_for_high_conviction_equity(
    in_memory_db, monkeypatch,
):
    _seed_eq_call(in_memory_db, call_id="c-it-buy", sector="IT")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23042.50)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(145.30, s, t))

    option_translation_job()

    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "NIFTY"
    assert oc.option_type == "CE"
    assert oc.option_strike == 23050  # ATM rounded from 23042.50 → 23050
    assert oc.generated_by == "option_translation"

    # Emits a pending proposal, not an open trade — approval opens it later.
    proposals = in_memory_db.query(TradeProposal).filter_by(call_id=oc.call_id).all()
    assert len(proposals) == 1
    prop = proposals[0]
    assert prop.status == "pending"
    assert prop.proposed_entry_price == 145.30
    assert prop.instrument_summary == "NIFTY 23050.0 CE 08-May"
    # segment="NSE" was passed explicitly -> expires at 15:30 IST == 10:00 UTC
    assert prop.expires_at.hour == 10 and prop.expires_at.minute == 0
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0


def test_translation_skips_low_conviction(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-low", conv=0.7)

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_skips_non_confirmed(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-newsonly",
                  conflict="News-only", conv=0.85)
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_skips_commodities(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-comm", sector="Commodities")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_banking_maps_to_banknifty(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-bank", sector="Banking",
                  ticker="HDFCBANK.NS")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 49567.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(520.0, s, t))

    option_translation_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").one()
    assert oc.option_underlying == "BANKNIFTY"
    assert oc.option_strike == 49600  # round to nearest 100


def test_translation_sell_signal_emits_pe(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-sell", direction="SELL")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(102.50, s, t))

    option_translation_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").one()
    assert oc.option_type == "PE"


def test_translation_cooldown_skips_duplicate_contracts(
    in_memory_db, monkeypatch,
):
    """Two same-sector high-conviction calls in same hour → only 1 option opened."""
    _seed_eq_call(in_memory_db, call_id="c-it-1", sector="IT",
                  ticker="TCS.NS")
    _seed_eq_call(in_memory_db, call_id="c-it-2", sector="IT",
                  ticker="INFY.NS")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(145.30, s, t))

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1


def test_translation_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="option_translation").all()
    assert len(runs) == 1
    assert runs[0].status == "success"


def test_translation_skips_when_premium_unavailable(
    in_memory_db, monkeypatch,
):
    _seed_eq_call(in_memory_db, call_id="c-no-premium")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(None))  # no quote

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_only_processes_calls_since_last_success(in_memory_db, monkeypatch):
    """Equity call from before the last successful run is NOT re-translated."""
    # Seed a "successful" prior run from 30 minutes ago
    prior_run = SchedulerJobRun(
        job_name="option_translation",
        status="success",
        finished_at=datetime.utcnow() - timedelta(minutes=30),
    )
    in_memory_db.add(prior_run); in_memory_db.commit()

    # Seed an old equity call from 1 hour ago (BEFORE prior run)
    old_call = BrainCall(
        call_id="c-old", article_id="a-old", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow() - timedelta(hours=1),
    )
    in_memory_db.add(old_call); in_memory_db.commit()

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(145.30, s, t))

    option_translation_job()

    # The old call (timestamp before prior_run.finished_at) is skipped
    assert in_memory_db.query(BrainCall).filter_by(asset_class="option").count() == 0


def test_translation_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """High-conviction equity call that would translate to an option is skipped at cap."""
    from src.options import translation_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
    from datetime import datetime, date
    from uuid import uuid4
    import time

    # Pre-fill option exposure to exact cap (₹2L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="NIFTY", option_strike=24500.0,
        option_expiry=date(2026, 4, 30), option_type="CE",
    ))
    in_memory_db.commit()

    # Seed a high-conviction equity call in IT sector (translates to NIFTY option)
    seed = BrainCall(
        call_id=uuid4().hex, article_id=f"seed-{uuid4().hex}",
        ticker="INFY.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5, reasoning="cap-exceed test",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed); in_memory_db.commit()

    monkeypatch.setattr(translation_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 24500.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, t: date(2026, 4, 30))
    monkeypatch.setattr("src.options.translation_job.get_option_snapshot",
                        lambda u, s, e, t: _snap(50.0, s, t))  # premium × 50 lot = ₹2500 notional

    translation_job.option_translation_job()

    # No new option BrainCall (still just the pre-fill PaperTrade, no option BrainCalls)
    option_calls = in_memory_db.query(BrainCall).filter_by(asset_class="option").all()
    assert len(option_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_translation")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
