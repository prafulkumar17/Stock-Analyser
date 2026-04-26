"""Verify Phase 2 schema changes: 2 new columns on BrainCall + 2 new tables."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.data.database import (
    BrainCall, ActiveSector, SchedulerJobRun,
)


def test_brain_call_has_sector_and_generated_by_columns(in_memory_db):
    """The two new columns must exist with correct defaults."""
    base = dict(
        ticker="IGL.NS", direction="BUY", entry_price="475-480",
        entry_window="next 2 hours", stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=2, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json='[]', source_news_json='[]', per_asset_snapshot_json='{}',
        thesis_id=str(uuid4()),
        emit_market_state="open", data_freshness="fresh",
        article_id="news-1", hour_bucket=12345,
    )
    c = BrainCall(**base)
    in_memory_db.add(c)
    in_memory_db.commit()

    # Defaults
    assert c.sector is None
    assert c.generated_by == "news_event"

    # Settable
    c.sector = "Energy"
    c.generated_by = "proactive"
    in_memory_db.commit()
    refetched = in_memory_db.query(BrainCall).filter_by(call_id=c.call_id).one()
    assert refetched.sector == "Energy"
    assert refetched.generated_by == "proactive"


def test_active_sector_table(in_memory_db):
    a = ActiveSector(sector="IT", enabled=True)
    in_memory_db.add(a)
    in_memory_db.commit()

    # PK constraint
    dup = ActiveSector(sector="IT", enabled=True)
    in_memory_db.add(dup)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_scheduler_job_run_table(in_memory_db):
    r = SchedulerJobRun(
        job_name="news_poll",
        started_at=datetime.utcnow(),
        status="success",
        summary="3 articles, 5 calls emitted",
    )
    in_memory_db.add(r)
    in_memory_db.commit()
    assert r.id is not None
    assert r.error is None
