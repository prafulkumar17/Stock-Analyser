"""Integration tests for the FastAPI proposal list/approve/reject/slots endpoints."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.data.database import BrainCall, TradeProposal, get_db


def _seed_equity_call(db, call_id, stop_loss=240.0, target_price=270.0,
                       ticker="RELIANCE.NS", direction="BUY"):
    call = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=ticker, direction=direction,
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class="equity",
    )
    db.add(call)
    db.commit()
    return call


def _seed_pending_proposal(db, call, proposal_id, asset_class="equity", entry=100.0):
    prop = TradeProposal(
        proposal_id=proposal_id,
        call_id=call.call_id,
        asset_class=asset_class,
        ticker=call.ticker,
        direction=call.direction,
        proposed_entry_price=entry,
        proposed_stop=call.stop_loss,
        proposed_target=call.target_price,
        instrument_summary=None,
        status="pending",
        created_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(hours=1),
    )
    db.add(prop)
    db.commit()
    return prop


@pytest.fixture
def client(in_memory_db):
    from src.api.proposals_routes import router
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: in_memory_db
    return TestClient(app)


def test_list_and_approve_flow(client, in_memory_db, monkeypatch):
    db = in_memory_db
    import src.options.approval as approval
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    call = _seed_equity_call(db, "c1", stop_loss=240.0, target_price=270.0)
    _seed_pending_proposal(db, call, "p1", asset_class="equity", entry=248.0)

    r = client.get("/proposals")
    assert r.status_code == 200 and r.json()[0]["proposal_id"] == "p1"

    r = client.post("/proposals/p1/approve")
    assert r.status_code == 200 and r.json()["ok"] is True

    assert client.get("/proposals").json() == []  # no longer pending


def test_reject_returns_404_when_not_found(client):
    r = client.post("/proposals/nope/reject")
    assert r.status_code == 404


def test_reject_marks_rejected(client, in_memory_db):
    db = in_memory_db
    call = _seed_equity_call(db, "c2")
    _seed_pending_proposal(db, call, "p2", asset_class="equity", entry=100.0)

    r = client.post("/proposals/p2/reject")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert client.get("/proposals").json() == []


def test_approve_returns_409_when_capped(client, in_memory_db, monkeypatch):
    db = in_memory_db
    import src.options.approval as approval
    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 0)
    call = _seed_equity_call(db, "c3")
    _seed_pending_proposal(db, call, "p3", asset_class="equity", entry=100.0)

    r = client.post("/proposals/p3/approve")
    assert r.status_code == 409


def test_slots_endpoint(client):
    r = client.get("/proposals/slots")
    assert r.status_code == 200
    body = r.json()
    assert body["max"] == body["open"] + body["available"]
