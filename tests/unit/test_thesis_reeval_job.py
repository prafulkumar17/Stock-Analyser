"""Tests for thesis_reeval_job — 15-min technical/fundamental thesis re-evaluation.

Auto-closes on EXIT verdict, auto-flips on REVERSE, updates conviction on HOLD.
Honors the 4h snapshot cache (we mock get_snapshot directly so cache is N/A).
"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

import src.notifier.ledger as ledgermod
from src.brain.rate_limiter import BrainRateLimitedError
from src.brain.schemas import PerAssetSnapshot
from src.data.database import BrainCall, PaperTrade, SchedulerJobRun


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _seed_call_and_trade(
    db, *, call_id="c1", ticker="TCS.NS", direction="BUY",
    entry=100.0, stop=90.0, target=110.0, asset_class="equity",
    conviction=0.85, time_horizon_days=5,
):
    """Create a BrainCall + open PaperTrade for testing."""
    call = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="market", entry_window="now",
        stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days, reasoning="entry rationale",
        tier_depth=1, tier_conflict="Confirmed", conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]",
        per_asset_snapshot_json="{}", thesis_id=str(uuid4()),
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class=asset_class,
    )
    db.add(call); db.commit()
    trade = PaperTrade(
        trade_id=uuid4().hex, call_id=call_id,
        ticker=ticker, direction=direction, sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=entry, quantity=10000.0 / entry,
        stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days,
        expires_at=datetime.utcnow() + timedelta(days=time_horizon_days),
        opened_at=datetime.utcnow() - timedelta(days=2),
        status="open", asset_class=asset_class,
    )
    db.add(trade); db.commit()
    return call, trade


def _patch_job_deps(monkeypatch, in_memory_db, tmp_path, *,
                    price=105.0, snapshot=None, verdict=None,
                    allow_reverse=False):
    """Stub out SessionLocal, get_close_price, get_snapshot, compare_thesis."""
    from src.notifier import jobs as jobs_mod

    monkeypatch.setattr(jobs_mod, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(jobs_mod, "get_close_price", lambda t: price)
    monkeypatch.setattr(jobs_mod, "LEDGER_PATH",
                        str(tmp_path / "ledger.xlsx"))
    # REVERSE auto-flip is opt-in now; legacy reverse tests pass allow_reverse=True.
    monkeypatch.setattr(jobs_mod, "THESIS_REEVAL_ALLOW_REVERSE", allow_reverse)

    snap = snapshot or PerAssetSnapshot(
        fundamental_score=7.0, technical_score=6.5,
        trend="Bullish", rsi=58.0, macd_signal="Bullish crossover",
        decision="BUY", final_score=6.8,
        recommended_entry="market", recommended_stop=95.0,
        recommended_target=120.0, current_price=105.0,
    )
    monkeypatch.setattr(jobs_mod, "get_snapshot",
                        lambda ticker, db: snap)

    verdict = verdict or {
        "action": "HOLD", "updated_conviction": 0.78,
        "reasoning": "thesis intact", "changes": ["RSI 58→62"],
    }
    monkeypatch.setattr(jobs_mod, "compare_thesis",
                        lambda bc, tr, sn: verdict)


# ---------------------------------------------------------------------------
# Scheduler-run telemetry
# ---------------------------------------------------------------------------


def test_reeval_records_scheduler_run(in_memory_db, monkeypatch, tmp_path):
    """Empty open-trades list — job still records a SchedulerJobRun."""
    from src.notifier.jobs import thesis_reeval_job
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)

    thesis_reeval_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="thesis_reeval").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert runs[0].finished_at is not None


def test_reeval_summary_includes_verdict_counts(
    in_memory_db, monkeypatch, tmp_path,
):
    """Summary string captures hold/exit/reverse counts."""
    from src.notifier.jobs import thesis_reeval_job
    _seed_call_and_trade(in_memory_db, call_id="c1")
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)

    thesis_reeval_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="thesis_reeval").all()
    summary = runs[0].summary or ""
    assert "hold" in summary.lower()


# ---------------------------------------------------------------------------
# HOLD path
# ---------------------------------------------------------------------------


def test_reeval_holds_when_verdict_is_hold(
    in_memory_db, monkeypatch, tmp_path,
):
    """HOLD verdict — trade stays open, BrainCall conviction is updated."""
    from src.notifier.jobs import thesis_reeval_job
    call, trade = _seed_call_and_trade(in_memory_db, conviction=0.85)
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path,
        verdict={
            "action": "HOLD", "updated_conviction": 0.72,
            "reasoning": "still ok", "changes": [],
        },
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    in_memory_db.refresh(call)
    assert trade.status == "open"
    assert trade.exit_reason is None
    assert call.conviction == pytest.approx(0.72)


# ---------------------------------------------------------------------------
# EXIT path
# ---------------------------------------------------------------------------


def test_reeval_exits_when_verdict_is_exit(
    in_memory_db, monkeypatch, tmp_path,
):
    """EXIT verdict — trade closed at current price with thesis_exit reason."""
    from src.notifier.jobs import thesis_reeval_job
    call, trade = _seed_call_and_trade(in_memory_db, entry=100.0)
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path, price=108.0,
        verdict={
            "action": "EXIT", "updated_conviction": 0.30,
            "reasoning": "fundamentals deteriorated", "changes": ["x"],
        },
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_thesis_exit"
    assert trade.exit_reason == "closed_thesis_exit"
    assert trade.exit_price == 108.0
    # P&L = (108 - 100) * (10000/100) = 800
    assert trade.realized_pnl_inr == pytest.approx(800.0, rel=0.01)


def test_reeval_exit_writes_ledger_xlsx(
    in_memory_db, monkeypatch, tmp_path,
):
    """EXIT path rewrites the Excel ledger after closing."""
    from src.notifier.jobs import thesis_reeval_job
    _seed_call_and_trade(in_memory_db)
    out = tmp_path / "ledger.xlsx"
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path, price=105.0,
        verdict={
            "action": "EXIT", "updated_conviction": 0.2,
            "reasoning": "x", "changes": [],
        },
    )
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))

    thesis_reeval_job()

    assert out.exists()


# ---------------------------------------------------------------------------
# REVERSE path
# ---------------------------------------------------------------------------


def test_reeval_reverses_closes_original_trade(
    in_memory_db, monkeypatch, tmp_path,
):
    """DEFAULT (reverse disabled): REVERSE verdict EXITS the trade; no flip."""
    from src.notifier.jobs import thesis_reeval_job
    call, trade = _seed_call_and_trade(
        in_memory_db, call_id="c1", direction="BUY", entry=100.0,
    )
    rev_snapshot = PerAssetSnapshot(
        fundamental_score=4.0, technical_score=3.0,
        trend="Bearish", rsi=30.0, macd_signal="Bearish crossover",
        decision="SELL", final_score=3.2,
        recommended_entry="market", recommended_stop=115.0,
        recommended_target=85.0, current_price=105.0,
    )
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path,
        price=105.0, snapshot=rev_snapshot,
        verdict={
            "action": "REVERSE", "updated_conviction": 0.7,
            "reasoning": "strong counter-thesis", "changes": ["x"],
        },
    )  # allow_reverse defaults False

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_thesis_exit"   # exits, not closed_reverse
    assert trade.exit_price == 105.0
    # and crucially: no opposite-direction trade auto-opened (respects approval)
    assert in_memory_db.query(PaperTrade).filter_by(status="open").count() == 0


def test_reeval_reverses_opens_opposite_direction_trade(
    in_memory_db, monkeypatch, tmp_path,
):
    """REVERSE verdict — a new opposite-direction trade is opened."""
    from src.notifier.jobs import thesis_reeval_job
    # This test asserts the REVERSE direction-flip logic, not the Task 2
    # stop/target width clamp — the snapshot's recommended levels here (stop
    # +9.5%, target -19% off the 105 flip price) are intentionally wide and
    # would otherwise be pulled in by the clamp's default 3%/6% bands.
    monkeypatch.setattr(ledgermod, "MAX_STOP_PCT", 0.99)
    monkeypatch.setattr(ledgermod, "MIN_STOP_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "MAX_TARGET_PCT", 0.99)
    call, trade = _seed_call_and_trade(
        in_memory_db, call_id="c1", ticker="TCS.NS",
        direction="BUY", entry=100.0,
    )
    rev_snapshot = PerAssetSnapshot(
        fundamental_score=4.0, technical_score=3.0,
        trend="Bearish", rsi=30.0, macd_signal="Bearish crossover",
        decision="SELL", final_score=3.2,
        recommended_entry="market", recommended_stop=115.0,
        recommended_target=85.0, current_price=105.0,
    )
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path,
        price=105.0, snapshot=rev_snapshot,
        verdict={
            "action": "REVERSE", "updated_conviction": 0.7,
            "reasoning": "x", "changes": [],
        },
        allow_reverse=True,  # legacy auto-flip path
    )

    thesis_reeval_job()

    open_trades = in_memory_db.query(PaperTrade).filter_by(
        ticker="TCS.NS", status="open").all()
    assert len(open_trades) == 1
    new_trade = open_trades[0]
    assert new_trade.direction == "SELL"      # flipped from BUY
    assert new_trade.entry_price == 105.0     # current price at flip
    assert new_trade.stop_loss == 115.0       # from snapshot.recommended_stop
    assert new_trade.target_price == 85.0     # from snapshot.recommended_target


def test_reeval_reverse_sell_to_buy_direction_flip(
    in_memory_db, monkeypatch, tmp_path,
):
    """REVERSE on a SELL trade opens a BUY (not another SELL)."""
    from src.notifier.jobs import thesis_reeval_job
    call, trade = _seed_call_and_trade(
        in_memory_db, call_id="c1", ticker="WIPRO.NS",
        direction="SELL", entry=200.0, stop=210.0, target=180.0,
    )
    rev_snapshot = PerAssetSnapshot(
        fundamental_score=8.0, technical_score=7.5, trend="Bullish",
        decision="BUY", final_score=7.6,
        recommended_entry="market", recommended_stop=185.0,
        recommended_target=220.0, current_price=195.0,
    )
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path,
        price=195.0, snapshot=rev_snapshot,
        verdict={
            "action": "REVERSE", "updated_conviction": 0.75,
            "reasoning": "x", "changes": [],
        },
        allow_reverse=True,  # legacy auto-flip path
    )

    thesis_reeval_job()

    new_open = in_memory_db.query(PaperTrade).filter_by(
        ticker="WIPRO.NS", status="open").all()
    assert len(new_open) == 1
    assert new_open[0].direction == "BUY"


def test_reeval_reverse_new_call_uses_synthetic_article_id(
    in_memory_db, monkeypatch, tmp_path,
):
    """The fabricated BrainCall for the reversal uses a sentinel article_id."""
    from src.notifier.jobs import thesis_reeval_job
    _seed_call_and_trade(in_memory_db, call_id="orig_c1", direction="BUY")
    _patch_job_deps(
        monkeypatch, in_memory_db, tmp_path, price=105.0,
        verdict={
            "action": "REVERSE", "updated_conviction": 0.6,
            "reasoning": "x", "changes": [],
        },
        allow_reverse=True,  # legacy auto-flip path
    )

    thesis_reeval_job()

    new_calls = (in_memory_db.query(BrainCall)
                   .filter(BrainCall.call_id != "orig_c1")
                   .all())
    assert len(new_calls) == 1
    assert new_calls[0].article_id.startswith("thesis_reeval:")
    assert new_calls[0].generated_by == "thesis_reeval"


# ---------------------------------------------------------------------------
# Skip / isolation paths
# ---------------------------------------------------------------------------


def test_reeval_skips_trade_within_min_hold(in_memory_db, monkeypatch, tmp_path):
    """A freshly opened trade is not re-judged until MIN_HOLD hours pass."""
    from src.notifier import jobs as jobs_mod
    from src.notifier.jobs import thesis_reeval_job
    _, trade = _seed_call_and_trade(in_memory_db)
    trade.opened_at = datetime.utcnow()  # override the 2-day-old default
    in_memory_db.commit()
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)
    monkeypatch.setattr(jobs_mod, "THESIS_REEVAL_MIN_HOLD_HOURS", 24.0)
    monkeypatch.setattr(
        "src.notifier.jobs.compare_thesis",
        lambda *a, **k: pytest.fail("young trade must be skipped by min-hold"),
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"


def test_reeval_skips_when_price_unavailable(
    in_memory_db, monkeypatch, tmp_path,
):
    """No price -> no LLM call, trade unchanged."""
    from src.notifier.jobs import thesis_reeval_job
    _, trade = _seed_call_and_trade(in_memory_db)
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path, price=None)
    # If compare_thesis gets called with no price, fail loudly
    monkeypatch.setattr(
        "src.notifier.jobs.compare_thesis",
        lambda *a, **k: pytest.fail("LLM should not be called without price"),
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"


def test_reeval_skips_option_trades(in_memory_db, monkeypatch, tmp_path):
    """Option re-eval requires premium-aware logic — skip for now."""
    from src.notifier.jobs import thesis_reeval_job
    _, trade = _seed_call_and_trade(
        in_memory_db, asset_class="option", ticker="NIFTY24DEC25000CE",
    )
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)
    monkeypatch.setattr(
        "src.notifier.jobs.compare_thesis",
        lambda *a, **k: pytest.fail("Options should be skipped"),
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"


def test_reeval_skips_when_brain_call_missing(
    in_memory_db, monkeypatch, tmp_path,
):
    """Orphan PaperTrade (no BrainCall) — skip, don't crash."""
    from src.notifier.jobs import thesis_reeval_job
    # Create orphan PaperTrade with no matching BrainCall
    trade = PaperTrade(
        trade_id=uuid4().hex, call_id="missing_call",
        ticker="ZZZ.NS", direction="BUY", sector="X",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=100.0, quantity=100.0,
        stop_loss=90.0, target_price=110.0,
        time_horizon_days=5,
        expires_at=datetime.utcnow() + timedelta(days=5),
        opened_at=datetime.utcnow(), status="open", asset_class="equity",
    )
    in_memory_db.add(trade); in_memory_db.commit()
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)
    monkeypatch.setattr(
        "src.notifier.jobs.compare_thesis",
        lambda *a, **k: pytest.fail("orphan trade should be skipped"),
    )

    thesis_reeval_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"


def test_reeval_skips_on_rate_limit(in_memory_db, monkeypatch, tmp_path):
    """LLM rate-limit — skip that trade, don't crash the batch."""
    from src.notifier.jobs import thesis_reeval_job
    _, trade = _seed_call_and_trade(in_memory_db)
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path)

    def _raise(*a, **k):
        raise BrainRateLimitedError("rate limited")

    monkeypatch.setattr("src.notifier.jobs.compare_thesis", _raise)

    thesis_reeval_job()  # must not raise

    in_memory_db.refresh(trade)
    assert trade.status == "open"


def test_reeval_isolates_per_trade_errors(
    in_memory_db, monkeypatch, tmp_path,
):
    """A bad trade doesn't block evaluation of the next trade."""
    from src.notifier.jobs import thesis_reeval_job
    _, t1 = _seed_call_and_trade(
        in_memory_db, call_id="c1", ticker="BAD.NS", direction="BUY",
    )
    _, t2 = _seed_call_and_trade(
        in_memory_db, call_id="c2", ticker="GOOD.NS", direction="BUY",
    )
    _patch_job_deps(monkeypatch, in_memory_db, tmp_path, price=105.0)

    # First trade errors, second succeeds with HOLD
    def _selective_compare(bc, tr, sn):
        if tr.get("ticker") == "BAD.NS":
            raise RuntimeError("simulated parse failure")
        return {
            "action": "HOLD", "updated_conviction": 0.7,
            "reasoning": "ok", "changes": [],
        }
    monkeypatch.setattr("src.notifier.jobs.compare_thesis", _selective_compare)

    thesis_reeval_job()  # must not raise

    in_memory_db.refresh(t1); in_memory_db.refresh(t2)
    assert t1.status == "open"      # error path — left alone
    assert t2.status == "open"      # HOLD — left alone
    # And the job still recorded success at the batch level
    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="thesis_reeval").all()
    assert runs[0].status == "success"
