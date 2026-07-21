"""Tests for src/api/positions_routes.py."""
import json
import threading
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.positions_routes import router
from src.data.database import BrainCall, PaperTrade, PositionAnalysisResult, PositionAnalysisRun


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_trade(db, asset_class="equity", status="open", option_underlying=None):
    trade_id = uuid.uuid4().hex
    call_id = uuid.uuid4().hex
    trade = PaperTrade(
        trade_id=trade_id,
        call_id=call_id,
        ticker="RELIANCE.NS",
        direction="BUY",
        asset_class=asset_class,
        sector="Energy",
        tier=1,
        conflict_bucket="Confirmed",
        generated_by="news_event",
        notional_inr=10000.0,
        entry_price=2450.0,
        quantity=4.0,
        time_horizon_days=30,
        expires_at=datetime.utcnow() + timedelta(days=30),
        opened_at=datetime.utcnow() - timedelta(days=5),
        status=status,
        current_price=2510.0,
        unrealized_pnl_inr=240.0,
        option_underlying=option_underlying,
    )
    bc = BrainCall(
        call_id=call_id,
        article_id=uuid.uuid4().hex,
        ticker="RELIANCE.NS",
        direction="BUY",
        entry_price="2450",
        entry_window="2-3 days",
        time_horizon_days=30,
        reasoning="Strong Q4 beat.",
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=0.82,
        ripple_chain_json=json.dumps({"event": "test", "tier_1": []}),
        source_news_json="[]",
        hour_bucket=10,
    )
    db.add(trade)
    db.add(bc)
    db.commit()
    return trade, bc


_VERDICT = {
    "action": "HOLD",
    "updated_conviction": 0.74,
    "reasoning": "Thesis intact.",
    "changes": ["RSI up", "Fundamentals unchanged"],
    "note": None,
    "error": None,
}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client(in_memory_db, monkeypatch):
    """FastAPI test client wired to the in-memory DB, with synchronous threading."""
    app = FastAPI()
    app.include_router(router)
    monkeypatch.setattr("src.api.positions_routes.SessionLocal", lambda: in_memory_db)

    # Run the background thread synchronously so tests don't race.
    # We replace the *module binding* in positions_routes rather than patching
    # threading.Thread globally — patching globally also intercepts
    # ThreadPoolExecutor's internal worker creation, causing it to deadlock.
    def _sync_thread(target=None, args=(), daemon=None, **kwargs):
        class _Immediate:
            def start(self):
                target(*args)
        return _Immediate()

    class _FakeThreading:
        Thread = staticmethod(_sync_thread)

        def __getattr__(self, name):
            return getattr(threading, name)

    monkeypatch.setattr("src.api.positions_routes.threading", _FakeThreading())
    return TestClient(app)


# ---------------------------------------------------------------------------
# POST /positions/analyse
# ---------------------------------------------------------------------------

def test_post_no_open_positions_returns_detail(client):
    r = client.post("/positions/analyse")
    assert r.status_code == 200
    assert r.json()["detail"] == "no open positions"


def test_post_returns_job_id_and_pending_status(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db)
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    r = client.post("/positions/analyse")
    assert r.status_code == 200
    body = r.json()
    assert "job_id" in body
    assert body["total_positions"] == 1


def test_post_creates_run_row(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db)
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    r = client.post("/positions/analyse")
    job_id = r.json()["job_id"]

    run = in_memory_db.query(PositionAnalysisRun).filter_by(run_id=job_id).first()
    assert run is not None
    assert run.status == "completed"
    assert run.total_positions == 1
    assert run.completed_positions == 1


def test_post_writes_equity_result_row(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db, asset_class="equity")
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    r = client.post("/positions/analyse")
    job_id = r.json()["job_id"]

    results = in_memory_db.query(PositionAnalysisResult).filter_by(run_id=job_id).all()
    assert len(results) == 1
    row = results[0]
    assert row.action == "HOLD"
    assert row.updated_conviction == 0.74
    assert row.error is None
    assert row.note is None
    changes = json.loads(row.changes_json)
    assert "RSI up" in changes


def test_post_unsupported_asset_class_is_skipped(client, in_memory_db, monkeypatch):
    """asset_class values outside equity/option (e.g. legacy 'mf' rows) are
    silently excluded from analysis — no LLM call, no result row."""
    _make_trade(in_memory_db, asset_class="mf")
    called = []
    monkeypatch.setattr(
        "src.api.positions_routes._analyse_one",
        lambda p, bc: called.append(1) or _VERDICT,
    )

    r = client.post("/positions/analyse")
    job_id = r.json()["job_id"]
    assert called == [], "unsupported asset classes must not trigger _analyse_one"

    results = in_memory_db.query(PositionAnalysisResult).filter_by(run_id=job_id).all()
    assert results == []

    run = in_memory_db.query(PositionAnalysisRun).filter_by(run_id=job_id).first()
    assert run.status == "completed"
    assert run.completed_positions == 0


def test_post_option_position_uses_option_underlying(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db, asset_class="option", option_underlying="NIFTY")

    captured = {}

    def _fake_analyse(position, bc_data):
        captured["ticker_used"] = (
            position["option_underlying"]
            if position["asset_class"] == "option"
            else position["ticker"]
        )
        return _VERDICT

    monkeypatch.setattr("src.api.positions_routes._analyse_one", _fake_analyse)

    client.post("/positions/analyse")
    assert captured["ticker_used"] == "NIFTY"


def test_post_missing_brain_call_writes_error_row(client, in_memory_db, monkeypatch):
    # Trade with no matching BrainCall
    trade_id = uuid.uuid4().hex
    call_id = uuid.uuid4().hex
    trade = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker="TCS.NS", direction="BUY",
        asset_class="equity", sector="IT", tier=1, conflict_bucket="Confirmed",
        generated_by="news_event", notional_inr=10000.0, entry_price=3500.0,
        quantity=2.0, time_horizon_days=30,
        expires_at=datetime.utcnow() + timedelta(days=30),
        opened_at=datetime.utcnow(), status="open",
    )
    in_memory_db.add(trade)
    in_memory_db.commit()

    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    r = client.post("/positions/analyse")
    job_id = r.json()["job_id"]

    row = in_memory_db.query(PositionAnalysisResult).filter_by(
        run_id=job_id, trade_id=trade_id
    ).first()
    assert row is not None
    assert row.error == "BrainCall not found for this trade"


def test_post_analyse_one_exception_writes_error_row(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db, asset_class="equity")
    monkeypatch.setattr(
        "src.api.positions_routes._analyse_one",
        lambda p, bc: (_ for _ in ()).throw(RuntimeError("LLM failed")),
    )

    r = client.post("/positions/analyse")
    job_id = r.json()["job_id"]

    row = in_memory_db.query(PositionAnalysisResult).filter_by(run_id=job_id).first()
    assert row.error == "LLM failed"
    assert row.action is None

    run = in_memory_db.query(PositionAnalysisRun).filter_by(run_id=job_id).first()
    assert run.status == "completed"  # job completes even on per-position errors


def test_post_skips_closed_trades(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db, status="closed")
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    r = client.post("/positions/analyse")
    assert r.json()["detail"] == "no open positions"


# ---------------------------------------------------------------------------
# GET /positions/analyse/{job_id}
# ---------------------------------------------------------------------------

def test_get_unknown_job_id_returns_404(client):
    r = client.get("/positions/analyse/doesnotexist")
    assert r.status_code == 404


def test_get_returns_run_status_and_results(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db)
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    post_r = client.post("/positions/analyse")
    job_id = post_r.json()["job_id"]

    get_r = client.get(f"/positions/analyse/{job_id}")
    assert get_r.status_code == 200
    body = get_r.json()

    assert body["job_id"] == job_id
    assert body["status"] == "completed"
    assert body["total_positions"] == 1
    assert body["completed_positions"] == 1
    assert len(body["results"]) == 1

    result = body["results"][0]
    assert result["action"] == "HOLD"
    assert result["updated_conviction"] == 0.74
    assert result["changes"] == ["RSI up", "Fundamentals unchanged"]
    assert result["error"] is None


def test_get_result_fields_complete(client, in_memory_db, monkeypatch):
    _make_trade(in_memory_db)
    monkeypatch.setattr("src.api.positions_routes._analyse_one", lambda p, bc: _VERDICT)

    job_id = client.post("/positions/analyse").json()["job_id"]
    body = client.get(f"/positions/analyse/{job_id}").json()
    result = body["results"][0]

    expected_keys = {
        "trade_id", "ticker", "direction", "asset_class",
        "entry_price", "current_price", "unrealized_pnl_inr",
        "days_open", "original_conviction", "updated_conviction",
        "action", "reasoning", "changes", "note", "analysed_at", "error",
    }
    assert expected_keys.issubset(result.keys())
