"""Tests for the MCX commodity option emit job."""
import time
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, TradeProposal,
)
from src.options.chain_fetcher import OptionSnapshot


_COMMODITY_OPTIONS_DISABLED_REASON = (
    "Commodity options disabled by strict trade_guard rule: emit job creates "
    "BrainCalls with stop_loss=None/target_price=None. Re-enable when "
    "commodity_job sets explicit stop/target."
)


def _snap(premium, spot=None, option_type="CE"):
    """Build a stub OptionSnapshot for a tradeable ATM leg.

    Callers pass the strike as `spot`. Because the strike is the ATM rounding
    of the mocked underlying spot, that keeps the leg within one strike
    interval of the reference spot and gives it zero intrinsic value — so
    validate_option_leg accepts it. A real delta is required too: legs without
    Greeks are now rejected as illiquid rather than given a flat 0.5/2.0 band.

    None premium → None snapshot so no-quote tests still resolve correctly.
    """
    if premium is None:
        return None
    return OptionSnapshot(
        premium=premium, underlying_spot=spot,
        iv=12.0, delta=0.5 if option_type == "CE" else -0.5,
        gamma=None, theta=None, vega=None,
        oi=None, volume=None, bid=None, ask=None,
    )


def _seed_commodity_call(db, ticker="MCX_GOLD", direction="BUY",
                         conviction=0.85, time_horizon_days=5,
                         tier_depth=1, tier_conflict="Confirmed",
                         timestamp=None):
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"seed-{uuid4().hex}",
        ticker=ticker,
        direction=direction,
        entry_price="market",
        entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=time_horizon_days,
        reasoning="seeded test call",
        tier_depth=tier_depth,
        tier_conflict=tier_conflict,
        conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="brain",
        timestamp=timestamp or datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",  # source call is equity-class even for commodity tickers
    )
    db.add(bc)
    db.commit()
    return bc


def test_commodity_specs_lookup():
    from src.options.commodity_job import COMMODITY_SPECS
    assert COMMODITY_SPECS["MCX_GOLD"]["upstox_underlying"] == "MCX_GOLDM"
    assert COMMODITY_SPECS["MCX_GOLD"]["lot_size"] == 100
    assert COMMODITY_SPECS["MCX_GOLD"]["strike_interval"] == 100
    assert COMMODITY_SPECS["MCX_CRUDEOIL"]["upstox_underlying"] == "MCX_CRUDEOILM"
    assert COMMODITY_SPECS["MCX_CRUDEOIL"]["lot_size"] == 10
    assert COMMODITY_SPECS["MCX_CRUDEOIL"]["strike_interval"] == 10


def test_emit_happy_path_creates_braincall_and_proposal(in_memory_db):
    from src.options import commodity_job

    seed = _seed_commodity_call(in_memory_db, ticker="MCX_GOLD",
                                direction="BUY", time_horizon_days=5)

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)):
        commodity_job.commodity_option_emit_job()

    # One option BrainCall created
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "MCX_GOLDM"
    assert oc.option_strike == 65000.0   # banker's rounding 65043 → 65000
    assert oc.option_type == "CE"        # BUY → CE
    assert oc.option_expiry == date(2026, 5, 5)
    assert oc.option_lot_size == 100
    assert oc.option_lots == 1
    assert oc.article_id == f"option-commodity-{seed.call_id}"

    # A pending proposal is created, not an open trade — approval opens it
    # later, at a fresh premium, expiring at the MCX evening close (23:30 IST).
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0
    proposals = in_memory_db.query(TradeProposal).filter_by(call_id=oc.call_id).all()
    assert len(proposals) == 1
    prop = proposals[0]
    assert prop.status == "pending"
    assert prop.proposed_entry_price == 120.0
    assert prop.instrument_summary == "MCX_GOLDM 65000.0 CE 05-May"
    # segment="MCX" was passed explicitly -> expires at 23:30 IST == 18:00 UTC
    assert prop.expires_at.hour == 18 and prop.expires_at.minute == 0


def test_emit_sell_call_becomes_pe(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_CRUDEOIL",
                         direction="SELL", time_horizon_days=5)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=6543.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(80.0, s, t)):
        commodity_job.commodity_option_emit_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").first()
    assert oc.option_type == "PE"
    assert oc.option_underlying == "MCX_CRUDEOILM"


def test_emit_skips_non_commodity_tickers(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="INFY.NS", direction="BUY")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_unknown_commodity(in_memory_db):
    """MCX_SILVER is not in COMMODITY_SPECS — skip without crash."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_SILVER", direction="BUY")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_low_conviction(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD", conviction=0.5)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_already_emitted(in_memory_db):
    """Re-running on the same source call doesn't double-emit."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65000.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)):
        commodity_job.commodity_option_emit_job()
        # Force re-process by setting last-success to long ago
        sjr = in_memory_db.query(SchedulerJobRun).first()
        sjr.finished_at = datetime.utcnow() - timedelta(hours=24)
        in_memory_db.commit()
        commodity_job.commodity_option_emit_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1


def test_emit_skips_when_open_option_exists_for_same_strike_expiry_type(in_memory_db):
    """Cooldown — already-open position at the same (underlying, strike, expiry, type)."""
    from src.options import commodity_job
    # Pre-create an open option position
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id="dummy", ticker="x",
        direction="BUY", quantity=100, entry_price=100.0,
        notional_inr=10000, status="open",
        asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=65000.0,
        option_expiry=date(2026, 5, 5), option_type="CE",
    ))
    in_memory_db.commit()

    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)):
        commodity_job.commodity_option_emit_job()

    # Still only 1 PaperTrade (the seeded one) — no new option call
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_when_no_spot(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=None):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_when_no_premium(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", return_value=_snap(None)):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_one_bad_call_doesnt_kill_run(in_memory_db):
    """Per-call try/except: a failing call is logged but doesn't abort the loop."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    _seed_commodity_call(in_memory_db, ticker="MCX_CRUDEOIL")

    def flaky_spot(underlying):
        if underlying == "MCX_GOLDM":
            raise RuntimeError("upstream chaos for gold only")
        return 6543.0

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", side_effect=flaky_spot), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(80.0, s, t)):
        commodity_job.commodity_option_emit_job()

    # Crude succeeded, Gold didn't — exactly 1 option call
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    assert option_calls[0].option_underlying == "MCX_CRUDEOILM"


def test_emit_atomic_rollback_on_proposal_failure(in_memory_db):
    """If create_proposal raises, the BrainCall add is rolled back too."""
    from src.options import commodity_job

    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")

    def boom(*args, **kwargs):
        raise RuntimeError("proposal insert failed")

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65000.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)), \
         patch("src.options.commodity_job.create_proposal", side_effect=boom):
        commodity_job.commodity_option_emit_job()

    # No ghost BrainCall
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_proactive_opens_2_legs_per_commodity(in_memory_db):
    from src.options import commodity_job

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot",
               side_effect=lambda u: 65043.0 if u == "MCX_GOLDM" else 6543.0), \
         patch("src.options.commodity_job._monthly_expiry",
               side_effect=lambda u, today: date(2026, 5, 5) if u == "MCX_GOLDM"
                                            else date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_snapshot",
               side_effect=lambda u, s, e, t: _snap(120.0 if u == "MCX_GOLDM" else 80.0, s, t)):
        commodity_job.commodity_proactive_job()

    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 4   # 2 commodities × 2 legs

    # Each commodity's two legs share a straddle_id
    straddles = {}
    for c in option_calls:
        straddles.setdefault(c.straddle_id, []).append(c)
    assert len(straddles) == 2
    for legs in straddles.values():
        assert len(legs) == 2
        assert {l.option_type for l in legs} == {"CE", "PE"}


def test_proactive_skips_existing_open_legs(in_memory_db):
    """If both legs of (commodity, strike, expiry) are already open, no new straddle."""
    from src.options import commodity_job

    # Pre-create both legs of a Goldm straddle
    for option_type in ("CE", "PE"):
        in_memory_db.add(PaperTrade(
            trade_id=uuid4().hex, call_id=f"pre-{option_type}",
            ticker="x", direction="BUY", quantity=100, entry_price=100.0,
            notional_inr=10000, status="open",
            asset_class="option",
            option_underlying="MCX_GOLDM", option_strike=65000.0,
            option_expiry=date(2026, 5, 5), option_type=option_type,
        ))
    in_memory_db.commit()

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot",
               side_effect=lambda u: 65043.0 if u == "MCX_GOLDM" else 6543.0), \
         patch("src.options.commodity_job._monthly_expiry",
               side_effect=lambda u, today: date(2026, 5, 5) if u == "MCX_GOLDM"
                                            else date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_snapshot",
               side_effect=lambda u, s, e, t: _snap(120.0 if u == "MCX_GOLDM" else 80.0, s, t)):
        commodity_job.commodity_proactive_job()

    # Goldm legs are dedup'd (0 new); Crudeoilm pair opens (2 new) = 2 option calls
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 2
    assert all(c.option_underlying == "MCX_CRUDEOILM" for c in option_calls)


def test_proactive_skips_when_no_spot(in_memory_db):
    from src.options import commodity_job
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=None):
        commodity_job.commodity_proactive_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_commodity_emit_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """High-conviction MCX_GOLD call is skipped when option exposure is at cap."""
    from src.options import commodity_job
    from src.ledger.allocation_guard import CAPS
    from datetime import date

    # Pre-fill at a DIFFERENT strike so the cooldown check (_has_open_option)
    # passes — that way the cap check is the actual gate that blocks the new call.
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=60000.0,
        option_expiry=date(2026, 5, 5), option_type="CE",
    ))
    in_memory_db.commit()

    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)):
        commodity_job.commodity_option_emit_job()

    # No new option BrainCall created
    option_calls = in_memory_db.query(BrainCall).filter_by(asset_class="option").all()
    assert len(option_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="commodity_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "1 cap_exceeded" in (last_run.summary or ""), (
        f"expected cap_exceeded counter == 1, got summary: {last_run.summary!r}"
    )


def test_commodity_proactive_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """Proactive straddle skips legs that would breach the option cap."""
    from src.options import commodity_job
    from src.ledger.allocation_guard import CAPS
    from datetime import date

    # Pre-fill option exposure to exact cap, at a DIFFERENT strike so cooldown doesn't match
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=60000.0,
        option_expiry=date(2026, 5, 5), option_type="CE",
    ))
    in_memory_db.commit()

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot",
               side_effect=lambda u: 65043.0 if u == "MCX_GOLDM" else 6543.0), \
         patch("src.options.commodity_job._monthly_expiry",
               side_effect=lambda u, today: date(2026, 5, 5) if u == "MCX_GOLDM"
                                            else date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_snapshot",
               side_effect=lambda u, s, e, t: _snap(120.0 if u == "MCX_GOLDM" else 80.0, s, t)):
        commodity_job.commodity_proactive_job()

    # No new proactive option BrainCalls
    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="commodity_proactive").all()
    assert len(proactive_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="commodity_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    # Both underlyings should report 0 legs because cap blocked them
    assert "0 legs" in (last_run.summary or "")


def test_commodity_proactive_both_legs_proposed_when_cap_has_room_for_only_one(
    in_memory_db, monkeypatch,
):
    """Both legs get PROPOSED even though only one leg's worth of notional
    cap headroom remains.

    Previously (pre-C4) this scenario opened exactly 1 leg: the first leg's
    `open_option_trade` call added its notional to `current_exposure`
    immediately, so the second leg's `can_open` check saw the (now full)
    cap and was skipped. Under propose->approve, `_emit_proactive_leg` only
    creates a TradeProposal — no PaperTrade, no notional added to
    `current_exposure` — so the second leg's `can_open` check still sees
    the SAME pre-fill exposure as the first leg and also passes. The global
    MAX_OPEN_TRADES count cap (src/options/approval.py) is what actually
    stops over-approving once slots run out.
    """
    from src.options import commodity_job
    from src.ledger.allocation_guard import CAPS
    from datetime import date

    # Pre-fill exposure so exactly one Goldm leg's worth of headroom remains
    # (premium=120, lot=100, lots=OPTION_LOTS_PER_TRADE → notional per leg).
    leg_notional = 120 * 100 * commodity_job.OPTION_LOTS_PER_TRADE
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"] - leg_notional, entry_price=100.0,
        quantity=(CAPS["option"] - leg_notional) / 100.0, status="open", asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=60000.0,  # different strike → cooldown ok
        option_expiry=date(2026, 5, 5), option_type="CE",
    ))
    in_memory_db.commit()

    # Use only Goldm so we don't have to model cross-commodity capacity
    monkeypatch.setattr(commodity_job, "COMMODITY_SPECS",
                        {"MCX_GOLD": commodity_job.COMMODITY_SPECS["MCX_GOLD"]})

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job._monthly_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_snapshot", side_effect=lambda u, s, e, t: _snap(120.0, s, t)):
        commodity_job.commodity_proactive_job()

    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="commodity_proactive").all()
    assert len(proactive_calls) == 2, (
        f"expected both legs proposed (cap only blocks realized/open exposure), "
        f"got {len(proactive_calls)} with types {[c.option_type for c in proactive_calls]}"
    )
    assert in_memory_db.query(PaperTrade).filter_by(
        asset_class="option", generated_by="commodity_proactive").count() == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="commodity_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "2 legs" in (last_run.summary or "")
