"""instant_emit_job creates a pending TradeProposal, not a PaperTrade (Task C4)."""
from uuid import uuid4

from src.data.database import BrainCall, TradeProposal, PaperTrade


def _patch_session_local(monkeypatch, db):
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: db)


def _seed_brain_call(db, call_id, ticker="TCS.NS", direction="BUY",
                     tier=1, conflict="Confirmed", conviction=0.85,
                     stop_loss=None, target_price=None, asset_class="equity"):
    c = BrainCall(
        call_id=call_id, article_id=call_id, ticker=ticker, direction=direction,
        entry_price="market", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=tier, tier_conflict=conflict, conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class=asset_class,
    )
    db.add(c); db.commit()
    return c


def test_instant_emit_only_proposes_confirmed_tier(in_memory_db, monkeypatch, patched_llm):
    """Default selectivity: Confirmed is proposed, News-only is skipped."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    monkeypatch.setattr("src.notifier.jobs.REGIME_FILTER_ENABLED", False)  # isolate tier gate
    _seed_brain_call(db, call_id="conf1", ticker="RELIANCE.NS", conflict="Confirmed",
                     stop_loss=240.0, target_price=270.0)
    _seed_brain_call(db, call_id="news1", ticker="TCS.NS", conflict="News-only",
                     stop_loss=240.0, target_price=270.0)

    from src.notifier.jobs import instant_emit_job
    instant_emit_job()

    assert db.query(TradeProposal).filter_by(
        call_id="conf1", status="pending").count() == 1
    assert db.query(TradeProposal).filter_by(call_id="news1").count() == 0


def test_instant_emit_regime_blocks_buy_allows_sell(in_memory_db, monkeypatch, patched_llm):
    """In a bearish regime, BUY proposals are suppressed; SELL still proposes."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    monkeypatch.setattr("src.notifier.jobs.REGIME_FILTER_ENABLED", True)
    # bearish regime (NIFTY below its MA)
    monkeypatch.setattr("src.analysis.market_regime.market_regime_bullish",
                        lambda *a, **k: False)
    _seed_brain_call(db, call_id="buy1", ticker="RELIANCE.NS", direction="BUY",
                     stop_loss=240.0, target_price=270.0)
    _seed_brain_call(db, call_id="sell1", ticker="TCS.NS", direction="SELL",
                     stop_loss=260.0, target_price=230.0)

    from src.notifier.jobs import instant_emit_job
    instant_emit_job()

    assert db.query(TradeProposal).filter_by(call_id="buy1").count() == 0     # blocked
    assert db.query(TradeProposal).filter_by(
        call_id="sell1", status="pending").count() == 1                       # allowed


def test_instant_emit_regime_bullish_allows_buy(in_memory_db, monkeypatch, patched_llm):
    """In a bullish regime, BUY proposals go through as normal."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    monkeypatch.setattr("src.notifier.jobs.REGIME_FILTER_ENABLED", True)
    monkeypatch.setattr("src.analysis.market_regime.market_regime_bullish",
                        lambda *a, **k: True)
    _seed_brain_call(db, call_id="buy1", ticker="RELIANCE.NS", direction="BUY",
                     stop_loss=240.0, target_price=270.0)

    from src.notifier.jobs import instant_emit_job
    instant_emit_job()

    assert db.query(TradeProposal).filter_by(
        call_id="buy1", status="pending").count() == 1


def test_instant_emit_creates_proposal_not_trade(in_memory_db, monkeypatch, patched_llm):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    _seed_brain_call(db, call_id="c1", ticker="RELIANCE.NS",
                     stop_loss=240.0, target_price=270.0, asset_class="equity")
    from src.notifier.jobs import instant_emit_job
    instant_emit_job()
    assert db.query(TradeProposal).filter_by(call_id="c1", status="pending").count() == 1
    assert db.query(PaperTrade).filter_by(call_id="c1").count() == 0


def test_instant_emit_proposal_carries_levels_and_entry_price(
    in_memory_db, monkeypatch, patched_llm,
):
    """The proposal should carry the fetched price + the call's stop/target,
    since approval (C3) is what actually opens the trade off a fresh price."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    _seed_brain_call(db, call_id="c1", ticker="RELIANCE.NS", direction="BUY",
                     stop_loss=240.0, target_price=270.0, asset_class="equity")
    from src.notifier.jobs import instant_emit_job
    instant_emit_job()

    prop = db.query(TradeProposal).filter_by(call_id="c1").one()
    assert prop.asset_class == "equity"
    assert prop.direction == "BUY"
    assert prop.proposed_entry_price == 250.0
    assert prop.proposed_stop == 240.0
    assert prop.proposed_target == 270.0


def test_instant_emit_proposal_is_idempotent_across_runs(
    in_memory_db, monkeypatch, patched_llm,
):
    """A call that already has a proposal must not get a second one on rerun."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    _seed_brain_call(db, call_id="c1", ticker="RELIANCE.NS",
                     stop_loss=240.0, target_price=270.0, asset_class="equity")
    from src.notifier.jobs import instant_emit_job
    instant_emit_job()
    instant_emit_job()  # second run

    assert db.query(TradeProposal).filter_by(call_id="c1").count() == 1


def test_instant_emit_skips_calls_with_an_existing_open_trade(
    in_memory_db, monkeypatch, patched_llm,
):
    """A call that already has an open PaperTrade (e.g. legacy/approved) must
    not also get a proposal — it's already handled."""
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    call = _seed_brain_call(db, call_id="c1", ticker="RELIANCE.NS",
                            stop_loss=240.0, target_price=270.0, asset_class="equity")
    db.add(PaperTrade(
        trade_id=str(uuid4()), call_id=call.call_id, ticker="RELIANCE.NS",
        direction="BUY", notional_inr=10000.0, entry_price=250.0,
        quantity=40.0, status="open", asset_class="equity",
    ))
    db.commit()

    from src.notifier.jobs import instant_emit_job
    instant_emit_job()

    assert db.query(TradeProposal).filter_by(call_id="c1").count() == 0
