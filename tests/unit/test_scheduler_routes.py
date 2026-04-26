"""Tests for the /scheduler/* REST endpoints."""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.data.database import ActiveSector, SchedulerJobRun
from src.scheduler.routes import router


@pytest.fixture
def client(in_memory_db, monkeypatch):
    """A FastAPI app mounting only the scheduler router, against the in-memory DB."""
    app = FastAPI()
    app.include_router(router)

    monkeypatch.setattr("src.scheduler.routes.SessionLocal", lambda: in_memory_db)
    return TestClient(app)


def test_get_status_when_scheduler_not_started(client, monkeypatch):
    monkeypatch.setattr("src.scheduler.routes.get_scheduler", lambda: None)
    monkeypatch.setattr("src.scheduler.routes.is_embedded_in_api", lambda: False)

    r = client.get("/scheduler/status")
    assert r.status_code == 200
    body = r.json()
    assert body["scheduler_running"] is False
    assert body["jobs"] == []
    assert body["active_sectors"] == []


def test_get_status_with_running_scheduler(client, in_memory_db, monkeypatch):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    class _FakeJob:
        def __init__(self, jid, next_run):
            self.id = jid
            self.next_run_time = next_run

    fake_sched = type("S", (), {
        "get_jobs": lambda self: [_FakeJob("news_poll", datetime.utcnow())],
    })()
    monkeypatch.setattr("src.scheduler.routes.get_scheduler", lambda: fake_sched)
    monkeypatch.setattr("src.scheduler.routes.is_embedded_in_api", lambda: True)

    r = client.get("/scheduler/status")
    body = r.json()
    assert body["scheduler_running"] is True
    assert body["embedded_in_api"] is True
    assert len(body["jobs"]) == 1
    assert body["jobs"][0]["id"] == "news_poll"
    assert body["active_sectors"] == ["IT"]


def test_get_runs_returns_recent(client, in_memory_db):
    for i in range(3):
        in_memory_db.add(SchedulerJobRun(
            job_name="news_poll", started_at=datetime.utcnow(),
            finished_at=datetime.utcnow(), status="success",
            summary=f"run {i}",
        ))
    in_memory_db.commit()

    r = client.get("/scheduler/runs")
    body = r.json()
    assert body["count"] == 3
    assert len(body["runs"]) == 3
    # Most recent first
    assert body["runs"][0]["summary"] == "run 2"


def test_get_runs_filters_by_job(client, in_memory_db):
    in_memory_db.add_all([
        SchedulerJobRun(job_name="news_poll", started_at=datetime.utcnow(),
                        status="success", summary="a"),
        SchedulerJobRun(job_name="proactive_scan", started_at=datetime.utcnow(),
                        status="success", summary="b"),
    ])
    in_memory_db.commit()

    r = client.get("/scheduler/runs?job=proactive_scan")
    body = r.json()
    assert body["count"] == 1
    assert body["runs"][0]["job_name"] == "proactive_scan"


def test_get_active_sectors(client, in_memory_db):
    in_memory_db.add_all([
        ActiveSector(sector="IT", enabled=True),
        ActiveSector(sector="Energy", enabled=True),
    ])
    in_memory_db.commit()

    r = client.get("/scheduler/active-sectors")
    body = r.json()
    assert sorted(body["active"]) == ["Energy", "IT"]
    assert "Banking" in body["available"]
    assert len(body["available"]) == 17


def test_put_active_sectors_replaces(client, in_memory_db):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    r = client.put("/scheduler/active-sectors",
                   json={"active": ["Banking", "Pharma"]})
    assert r.status_code == 200
    body = r.json()
    assert sorted(body["active"]) == ["Banking", "Pharma"]
    # Verify DB
    rows = in_memory_db.query(ActiveSector).all()
    assert {r.sector for r in rows} == {"Banking", "Pharma"}


def test_put_active_sectors_rejects_unknown(client):
    r = client.put("/scheduler/active-sectors",
                   json={"active": ["FakeSector"]})
    assert r.status_code == 400
    assert "unknown sector" in r.json()["detail"].lower()
