"""Tests for the mark_to_market_job."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
from src.notifier.jobs import mark_to_market_job


def _seed_call_and_trade(db, call_id, ticker="TCS.NS", direction="BUY",
                         entry=100.0, stop=90.0, target=110.0,
                         time_horizon_days=5):
    call = BrainCall(
        call_id=call_id, article_id="a1", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x", stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
    )
    db.add(call); db.commit()
    trade = PaperTrade(
        trade_id=uuid4().hex, call_id=call_id,
        ticker=ticker, direction=direction, sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=entry, quantity=10000.0/entry,
        stop_loss=stop, target_price=target,
        time_horizon_days=time_horizon_days,
        expires_at=datetime.utcnow() + timedelta(days=time_horizon_days),
        opened_at=datetime.utcnow(), status="open",
    )
    db.add(trade); db.commit()
    return trade


def test_mtm_closes_position_when_target_hit(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_trade(in_memory_db, "c1", entry=100.0, target=110.0)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 115.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 110.0


def test_mtm_marks_unrealized_when_no_trigger(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_trade(in_memory_db, "c1", entry=100.0,
                                  stop=90.0, target=110.0)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 105.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"
    assert trade.current_price == 105.0
    assert trade.unrealized_pnl_inr > 0


def test_mtm_writes_ledger_xlsx(in_memory_db, monkeypatch, tmp_path):
    _seed_call_and_trade(in_memory_db, "c1")

    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))

    mark_to_market_job()

    assert out.exists()


def test_mtm_skips_position_when_price_unavailable(
    in_memory_db, monkeypatch, tmp_path,
):
    """Delisted/no-data tickers — keep position open, don't crash."""
    trade = _seed_call_and_trade(in_memory_db, "c1")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: None)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "open"  # not closed


def test_mtm_records_scheduler_run(in_memory_db, monkeypatch, tmp_path):
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="mark_to_market").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
