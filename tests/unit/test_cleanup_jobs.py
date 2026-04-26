"""Tests for thesis_expiry and cache_cleanup jobs."""
from datetime import datetime, timedelta
from uuid import uuid4

from src.data.database import (
    ActiveThesis, BrainRunLog, PerAssetSnapshotCache, SchedulerJobRun,
    UniverseNomination,
)
from src.scheduler.jobs import thesis_expiry_job, cache_cleanup_job


def _add_thesis(db, status="open", expires_at=None):
    if expires_at is None:
        expires_at = datetime.utcnow() + timedelta(days=5)
    t = ActiveThesis(
        thesis_id=str(uuid4()), asset="TCS.NS", direction="BUY",
        opened_at=datetime.utcnow(), expires_at=expires_at,
        conviction=0.7, source_news_ids_json="[]", status=status,
    )
    db.add(t); db.commit()
    return t


def test_thesis_expiry_marks_only_expired_open(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)

    expired = _add_thesis(in_memory_db, status="open",
                          expires_at=datetime.utcnow() - timedelta(hours=1))
    not_expired = _add_thesis(in_memory_db, status="open",
                              expires_at=datetime.utcnow() + timedelta(days=2))
    already_closed = _add_thesis(in_memory_db, status="reversed",
                                 expires_at=datetime.utcnow() - timedelta(hours=1))

    thesis_expiry_job()

    in_memory_db.refresh(expired)
    in_memory_db.refresh(not_expired)
    in_memory_db.refresh(already_closed)

    assert expired.status == "expired"
    assert expired.closed_at is not None
    assert not_expired.status == "open"
    assert already_closed.status == "reversed"  # unchanged


def test_thesis_expiry_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    _add_thesis(in_memory_db, status="open",
                expires_at=datetime.utcnow() - timedelta(hours=1))

    thesis_expiry_job()

    run = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="thesis_expiry").one()
    assert run.status == "success"
    assert "1" in run.summary  # 1 expired


def test_cache_cleanup_drops_old_snapshots(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)

    fresh = PerAssetSnapshotCache(
        ticker="TCS.NS", snapshot_json="{}",
        as_of=datetime.utcnow() - timedelta(hours=1),
    )
    old = PerAssetSnapshotCache(
        ticker="INFY.NS", snapshot_json="{}",
        as_of=datetime.utcnow() - timedelta(days=10),
    )
    in_memory_db.add_all([fresh, old])
    in_memory_db.commit()

    cache_cleanup_job()

    remaining = in_memory_db.query(PerAssetSnapshotCache).all()
    tickers = {r.ticker for r in remaining}
    assert tickers == {"TCS.NS"}


def test_cache_cleanup_drops_old_nominations(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)

    fresh = UniverseNomination(
        ticker="A.NS", valid=True,
        validated_at=datetime.utcnow() - timedelta(days=10),
    )
    old = UniverseNomination(
        ticker="B.NS", valid=True,
        validated_at=datetime.utcnow() - timedelta(days=70),
    )
    in_memory_db.add_all([fresh, old])
    in_memory_db.commit()

    cache_cleanup_job()

    remaining = in_memory_db.query(UniverseNomination).all()
    assert {r.ticker for r in remaining} == {"A.NS"}


def test_cache_cleanup_drops_old_brain_run_log(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)

    fresh = BrainRunLog(
        run_id="r1", node_name="ripple_expand", action="ok",
        timestamp=datetime.utcnow() - timedelta(days=5),
    )
    old = BrainRunLog(
        run_id="r2", node_name="ripple_expand", action="ok",
        timestamp=datetime.utcnow() - timedelta(days=40),
    )
    in_memory_db.add_all([fresh, old])
    in_memory_db.commit()

    cache_cleanup_job()

    remaining = in_memory_db.query(BrainRunLog).all()
    assert {r.run_id for r in remaining} == {"r1"}
