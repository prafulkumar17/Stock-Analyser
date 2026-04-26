# Scheduler + Sector Universes — Implementation Plan (Phase 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 2 scheduler that runs the brain 24/7, tags every emitted call with a sector, runs a daily proactive per-sector scan, and exposes status/control via REST endpoints.

**Architecture:** New `src/scheduler/` package built on APScheduler. Two entry points share the same `start()` function — embedded in FastAPI startup (default) or `python -m src.scheduler.worker` (separate process). Four jobs: news_poll (15min), proactive_scan (daily 16:00 IST), thesis_expiry (daily 04:00 IST), cache_cleanup (daily 04:30 IST). Sector taxonomy in JSON (static); active sectors in DB (runtime-editable via REST).

**Tech Stack:** Python 3.11+, FastAPI, APScheduler (already in `requirements.txt`), `zoneinfo` (stdlib), SQLAlchemy, pytest.

**Spec:** `docs/superpowers/specs/2026-04-26-scheduler-and-sectors-design.md`

**Builds on:** Phase 1 (`src/brain/`)

---

## Pre-flight notes for the implementing engineer

- The repo has Phase 1 complete: `src/brain/` (8 modules), `src/data/database.py` (8 brain tables), 70 tests passing.
- APScheduler is already in `requirements.txt` (was added for Phase 2). No new deps needed.
- Use `zoneinfo` (Python 3.11+ stdlib) for timezones. `ZoneInfo("Asia/Kolkata")`.
- `python -m pytest` not bare `pytest` (PATH thing on this machine).
- Working on `main` branch (user consent given).
- All Phase 1 code is **untouched** except: 2 new columns on `BrainCall` (`sector`, `generated_by`), 2 new tables (`ActiveSector`, `SchedulerJobRun`), startup hook + router registration in `src/main.py`.
- Schema migration strategy: no Alembic. Existing `test.db` in dev needs to be deleted before first run with new schema (`Base.metadata.create_all()` only adds new tables, not new columns to existing tables). Plan instructs the engineer to delete `test.db` after Task 1 if they have one.

---

## Task 1: Schema changes — 2 new columns + 2 new tables

**Files:**
- Modify: `src/data/database.py`
- Create: `tests/unit/test_phase2_tables.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_phase2_tables.py`:

```python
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
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_phase2_tables.py -v
```

Expected: ImportError on `ActiveSector` and `SchedulerJobRun`.

- [ ] **Step 3: Modify the BrainCall class**

Open `src/data/database.py`. Find the `BrainCall` class. Inside it, after the `data_freshness` Column line and before `timestamp`, add these two new columns:

```python
    sector = Column(String, index=True, nullable=True)
    generated_by = Column(String, default="news_event")
```

So the relevant portion of `BrainCall` becomes:

```python
    data_freshness = Column(String)
    sector = Column(String, index=True, nullable=True)
    generated_by = Column(String, default="news_event")
    timestamp = Column(DateTime, default=datetime.utcnow)
    hour_bucket = Column(Integer, nullable=False)
```

- [ ] **Step 4: Append the two new tables**

In `src/data/database.py`, after the `PerAssetSnapshotCache` class (which is currently the last class before `init_db()`), append:

```python
class ActiveSector(Base):
    """Sectors currently active for the proactive_scan job. Editable via REST."""
    __tablename__ = "active_sectors"

    sector = Column(String, primary_key=True)
    enabled = Column(Boolean, default=True)
    enabled_at = Column(DateTime, default=datetime.utcnow)


class SchedulerJobRun(Base):
    """Job-run history for the scheduler."""
    __tablename__ = "scheduler_job_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_name = Column(String, index=True)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String)              # 'success' | 'partial' | 'error'
    summary = Column(Text)
    error = Column(Text, nullable=True)
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_phase2_tables.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Run the full unit suite to confirm no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: All Phase 1 unit tests still pass + 3 new ones (52 + 3 = 55).

- [ ] **Step 7: Commit**

```bash
git add src/data/database.py tests/unit/test_phase2_tables.py
git commit -m "feat(scheduler): add ActiveSector + SchedulerJobRun tables and BrainCall.sector/generated_by columns"
```

- [ ] **Step 8: One-time DB reset note for the engineer**

Local dev DB (`test.db`) won't auto-pick-up the new columns since `Base.metadata.create_all()` only adds missing tables. After this task:

```bash
# If test.db exists and you want to start fresh:
rm test.db
python -m src.data.database   # recreates with new schema
```

(Tests use in-memory DB so they aren't affected; this is purely for the dev SQLite file.)

---

## Task 2: sectors.json + sectors.py module

**Files:**
- Create: `src/brain/universe_data/sectors.json`
- Create: `src/scheduler/__init__.py`
- Create: `src/scheduler/sectors.py`
- Create: `tests/unit/test_sectors.py`

- [ ] **Step 1: Create the sectors.json data file**

```bash
mkdir -p src/scheduler
touch src/scheduler/__init__.py
```

Write `src/brain/universe_data/sectors.json`:

```json
{
  "sectors": ["IT", "Banking", "Energy", "Pharma", "Auto", "Metals", "FMCG",
              "Telecom", "Utilities", "Cement", "Capital Goods", "Consumer Durables",
              "Insurance", "Retail", "Aviation", "Commodities", "Other"],
  "ticker_to_sector": {
    "TCS.NS": "IT", "INFY.NS": "IT", "WIPRO.NS": "IT", "HCLTECH.NS": "IT", "TECHM.NS": "IT",
    "HDFCBANK.NS": "Banking", "ICICIBANK.NS": "Banking", "SBIN.NS": "Banking",
    "KOTAKBANK.NS": "Banking", "AXISBANK.NS": "Banking", "INDUSINDBK.NS": "Banking",
    "BAJFINANCE.NS": "Banking",
    "RELIANCE.NS": "Energy", "BPCL.NS": "Energy", "HPCL.NS": "Energy", "IOC.NS": "Energy",
    "ONGC.NS": "Energy", "GAIL.NS": "Energy", "IGL.NS": "Energy", "MGL.NS": "Energy",
    "PETRONET.NS": "Energy", "COALINDIA.NS": "Energy",
    "SUNPHARMA.NS": "Pharma", "CIPLA.NS": "Pharma", "DRREDDY.NS": "Pharma", "DIVISLAB.NS": "Pharma",
    "MARUTI.NS": "Auto", "TATAMOTORS.NS": "Auto", "BAJAJ-AUTO.NS": "Auto",
    "M&M.NS": "Auto", "HEROMOTOCO.NS": "Auto", "EICHERMOT.NS": "Auto",
    "TATASTEEL.NS": "Metals", "JSWSTEEL.NS": "Metals", "VEDL.NS": "Metals",
    "ITC.NS": "FMCG", "HINDUNILVR.NS": "FMCG", "NESTLEIND.NS": "FMCG",
    "BRITANNIA.NS": "FMCG", "TATACONSUM.NS": "FMCG",
    "BHARTIARTL.NS": "Telecom",
    "NTPC.NS": "Utilities", "POWERGRID.NS": "Utilities",
    "ULTRACEMCO.NS": "Cement", "GRASIM.NS": "Cement",
    "LT.NS": "Capital Goods", "ADANIPORTS.NS": "Capital Goods", "ADANIENT.NS": "Capital Goods",
    "ASIANPAINT.NS": "Consumer Durables", "TITAN.NS": "Consumer Durables",
    "SBILIFE.NS": "Insurance", "HDFCLIFE.NS": "Insurance",
    "DMART.NS": "Retail",
    "INDIGO.NS": "Aviation"
  }
}
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_sectors.py`:

```python
"""Tests for sector_for_ticker and active-sector queries."""
import pytest

from src.scheduler.sectors import (
    sector_for_ticker, available_sectors,
    get_active_sectors, set_active_sectors, seed_active_sectors_if_empty,
)
from src.data.database import ActiveSector


@pytest.mark.parametrize("ticker, expected", [
    ("TCS.NS", "IT"),
    ("INFY.NS", "IT"),
    ("HDFCBANK.NS", "Banking"),
    ("RELIANCE.NS", "Energy"),
    ("IGL.NS", "Energy"),
    ("INDIGO.NS", "Aviation"),
    ("MCX_GOLD", "Commodities"),
    ("MCX_CRUDE", "Commodities"),
    ("MCX_NATURAL_GAS", "Commodities"),
    ("UNKNOWN.NS", "Other"),
    ("FAKE.BO", "Other"),
])
def test_sector_for_ticker(ticker, expected):
    assert sector_for_ticker(ticker) == expected


def test_available_sectors_contains_canonical_list():
    sectors = available_sectors()
    assert "IT" in sectors
    assert "Commodities" in sectors
    assert "Other" in sectors
    assert len(sectors) == 17


def test_get_active_sectors_empty(in_memory_db):
    assert get_active_sectors(in_memory_db) == []


def test_set_active_sectors_replaces(in_memory_db):
    set_active_sectors(["IT", "Energy"], in_memory_db)
    assert sorted(get_active_sectors(in_memory_db)) == ["Energy", "IT"]

    # Replace, not append
    set_active_sectors(["Banking"], in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]


def test_set_active_sectors_rejects_unknown(in_memory_db):
    with pytest.raises(ValueError, match="unknown sector"):
        set_active_sectors(["NotASector"], in_memory_db)


def test_seed_active_sectors_only_when_empty(in_memory_db):
    # Empty -> seeds defaults
    seed_active_sectors_if_empty(in_memory_db)
    seeded = sorted(get_active_sectors(in_memory_db))
    assert seeded == ["Commodities", "Energy", "IT"]

    # Non-empty -> no-op
    set_active_sectors(["Banking"], in_memory_db)
    seed_active_sectors_if_empty(in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]
```

- [ ] **Step 3: Run, confirm failure**

```bash
python -m pytest tests/unit/test_sectors.py -v
```

Expected: ImportError on `src.scheduler.sectors`.

- [ ] **Step 4: Implement sectors.py**

Write `src/scheduler/sectors.py`:

```python
"""
Sector taxonomy and active-sector management.

`sector_for_ticker(ticker)` is a pure lookup against the static JSON map
plus rules for MCX symbols and off-list tickers.

The active-sector list lives in the `active_sectors` table, queried/edited
via the public functions here.
"""
import json
import re
from pathlib import Path

from sqlalchemy.orm import Session

from src.data.database import ActiveSector


_DATA_FILE = Path(__file__).parent.parent / "brain" / "universe_data" / "sectors.json"
_DATA = json.loads(_DATA_FILE.read_text())

CANONICAL_SECTORS: list[str] = _DATA["sectors"]
TICKER_TO_SECTOR: dict[str, str] = _DATA["ticker_to_sector"]

DEFAULT_SEED_ACTIVE: list[str] = ["IT", "Energy", "Commodities"]

_MCX_PATTERN = re.compile(r"^MCX_[A-Z_]+$")


def sector_for_ticker(ticker: str) -> str:
    """Return canonical sector for a ticker. 'Other' for unknowns."""
    if ticker in TICKER_TO_SECTOR:
        return TICKER_TO_SECTOR[ticker]
    if _MCX_PATTERN.match(ticker):
        return "Commodities"
    return "Other"


def available_sectors() -> list[str]:
    """Return the canonical list of sector names."""
    return list(CANONICAL_SECTORS)


def get_active_sectors(db: Session) -> list[str]:
    """Return list of sector names currently enabled."""
    rows = (db.query(ActiveSector)
              .filter(ActiveSector.enabled == True)  # noqa: E712
              .all())
    return [r.sector for r in rows]


def set_active_sectors(sectors: list[str], db: Session) -> None:
    """Replace the active-sector list. Raises ValueError on unknown sector."""
    for s in sectors:
        if s not in CANONICAL_SECTORS:
            raise ValueError(f"unknown sector: {s}")

    # Replace: clear all, add the new ones.
    db.query(ActiveSector).delete()
    for s in sectors:
        db.add(ActiveSector(sector=s, enabled=True))
    db.commit()


def seed_active_sectors_if_empty(db: Session) -> None:
    """If active_sectors table is empty, seed with DEFAULT_SEED_ACTIVE."""
    if db.query(ActiveSector).count() == 0:
        set_active_sectors(DEFAULT_SEED_ACTIVE, db)
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_sectors.py -v
```

Expected: all sector tests pass (~16 tests including the parametrize cases).

- [ ] **Step 6: Commit**

```bash
git add src/brain/universe_data/sectors.json src/scheduler/__init__.py src/scheduler/sectors.py tests/unit/test_sectors.py
git commit -m "feat(scheduler): add sectors.json mapping + sector_for_ticker module"
```

---

## Task 3: scheduler.py — APScheduler factory + start/stop

**Files:**
- Create: `src/scheduler/scheduler.py`
- Create: `tests/unit/test_scheduler_lifecycle.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_scheduler_lifecycle.py`:

```python
"""Tests for scheduler start/stop lifecycle and job registration."""
import pytest

from src.scheduler.scheduler import (
    start, stop, get_scheduler, is_embedded_in_api,
)


@pytest.fixture(autouse=True)
def stop_scheduler_after_test():
    """Ensure no scheduler is left running between tests."""
    yield
    stop()


def test_start_returns_scheduler_with_4_jobs(monkeypatch):
    # Patch seed_active_sectors_if_empty to avoid needing the real DB
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    sched = start(embedded_in_api=True)
    assert sched is not None
    job_ids = {j.id for j in sched.get_jobs()}
    assert job_ids == {"news_poll", "proactive_scan", "thesis_expiry", "cache_cleanup"}


def test_start_is_idempotent(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    s1 = start(embedded_in_api=True)
    s2 = start(embedded_in_api=True)
    assert s1 is s2


def test_is_embedded_in_api_reflects_start_arg(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    start(embedded_in_api=False)
    assert is_embedded_in_api() is False


def test_stop_clears_scheduler(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    start(embedded_in_api=True)
    assert get_scheduler() is not None
    stop()
    assert get_scheduler() is None
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_scheduler_lifecycle.py -v
```

Expected: ImportError on `src.scheduler.scheduler`.

- [ ] **Step 3: Implement scheduler.py**

Write `src/scheduler/scheduler.py`:

```python
"""
APScheduler factory + start/stop lifecycle.

Two ways to invoke `start()`:
- embedded_in_api=True  -> called from FastAPI startup hook (in-process)
- embedded_in_api=False -> called from `python -m src.scheduler.worker`

Both modes register the same 4 jobs against the same in-process
BackgroundScheduler. The flag is purely for reporting via /scheduler/status.
"""
from typing import Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger


IST = ZoneInfo("Asia/Kolkata")


_scheduler: Optional[BackgroundScheduler] = None
_embedded_in_api: bool = False


def get_scheduler() -> Optional[BackgroundScheduler]:
    return _scheduler


def is_embedded_in_api() -> bool:
    return _embedded_in_api


def _seed_active_sectors_if_empty() -> None:
    """Hook out for testing — wraps the DB-touching seed call."""
    from src.data.database import SessionLocal
    from src.scheduler.sectors import seed_active_sectors_if_empty
    db = SessionLocal()
    try:
        seed_active_sectors_if_empty(db)
    finally:
        db.close()


def start(embedded_in_api: bool = True) -> BackgroundScheduler:
    """
    Initialise and start the BackgroundScheduler with all 4 jobs.

    Idempotent: a second call returns the existing scheduler.
    """
    global _scheduler, _embedded_in_api
    if _scheduler is not None:
        return _scheduler

    _embedded_in_api = embedded_in_api

    # Lazy import to avoid circular: jobs.py imports from this module
    from src.scheduler.jobs import (
        news_poll_job, proactive_scan_job,
        thesis_expiry_job, cache_cleanup_job,
    )

    sched = BackgroundScheduler(timezone=IST)
    sched.add_job(
        news_poll_job,
        IntervalTrigger(minutes=15),
        id="news_poll",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        proactive_scan_job,
        CronTrigger(hour=16, minute=0, timezone=IST),
        id="proactive_scan",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        thesis_expiry_job,
        CronTrigger(hour=4, minute=0, timezone=IST),
        id="thesis_expiry",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        cache_cleanup_job,
        CronTrigger(hour=4, minute=30, timezone=IST),
        id="cache_cleanup",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    _seed_active_sectors_if_empty()
    sched.start()
    _scheduler = sched
    return sched


def stop() -> None:
    """Stop and clear the scheduler. No-op if not started."""
    global _scheduler, _embedded_in_api
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
    _embedded_in_api = False
```

- [ ] **Step 4: Note — jobs.py doesn't exist yet**

The 4 imported functions (`news_poll_job` etc.) don't exist yet. Tests will still fail on `start()` because the import will fail. Create a temporary stub `src/scheduler/jobs.py` so this task's tests can run:

```python
"""Stub job functions — real implementations come in Tasks 4-6."""

def news_poll_job():
    pass

def proactive_scan_job():
    pass

def thesis_expiry_job():
    pass

def cache_cleanup_job():
    pass
```

(Tasks 4-6 will replace these with real implementations.)

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_scheduler_lifecycle.py -v
```

Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
git add src/scheduler/scheduler.py src/scheduler/jobs.py tests/unit/test_scheduler_lifecycle.py
git commit -m "feat(scheduler): add APScheduler factory with 4 jobs (job stubs)"
```

---

## Task 4: news_poll_job

**Files:**
- Modify: `src/scheduler/jobs.py` (replace stub with real `news_poll_job`)
- Create: `tests/unit/test_news_poll_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_news_poll_job.py`:

```python
"""Tests for the news_poll job."""
from unittest.mock import patch
from uuid import uuid4

from src.brain.schemas import (
    Article, Call, NewsSource, PerAssetSnapshot,
)
from src.data.database import BrainCall, SchedulerJobRun
from src.scheduler.jobs import news_poll_job


def _sample_article(aid="a1", title="x"):
    return Article(article_id=aid, source="rss", title=title, url="u",
                   published_at="t", summary="")


def _seed_brain_call(db, call_id, ticker="TCS.NS", article_id="a1"):
    """Create a BrainCall row directly in the DB (simulates what the brain emitted)."""
    row = BrainCall(
        call_id=call_id, article_id=article_id, ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.8,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(row); db.commit()
    return row


def test_news_poll_tags_emitted_calls_with_sector(in_memory_db, monkeypatch):
    """Each emitted call should get sector populated from sector_for_ticker()."""
    article = _sample_article(aid="a1", title="TCS Q4")

    def fake_run_brain(art, db):
        cid = uuid4().hex
        _seed_brain_call(db, cid, ticker="TCS.NS", article_id=art.article_id)
        return [cid]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [article])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)

    news_poll_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1
    assert rows[0].sector == "IT"


def test_news_poll_records_run_with_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article",
                        lambda a, db: [])

    news_poll_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(job_name="news_poll").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "0 articles" in runs[0].summary
    assert runs[0].finished_at is not None


def test_news_poll_continues_on_per_article_failure(in_memory_db, monkeypatch):
    """One bad article must not poison the batch."""
    a1 = _sample_article(aid="a1", title="x")
    a2 = _sample_article(aid="a2", title="y")

    def fake_run_brain(art, db):
        if art.article_id == "a1":
            raise RuntimeError("boom")
        cid = uuid4().hex
        _seed_brain_call(db, cid, ticker="TCS.NS", article_id=art.article_id)
        return [cid]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [a1, a2])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)

    news_poll_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1  # only a2's call
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"
    assert "2 articles, 1 calls emitted" in runs[0].summary


def test_news_poll_marks_run_error_on_fatal_failure(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.ingest_all",
        lambda db: (_ for _ in ()).throw(RuntimeError("DB connection lost")),
    )

    news_poll_job()  # must not raise

    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "error"
    assert "DB connection lost" in runs[0].error
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_news_poll_job.py -v
```

Expected: tests fail because `news_poll_job` is a stub.

- [ ] **Step 3: Replace the stub with the real implementation**

Replace `src/scheduler/jobs.py` (entire file) with:

```python
"""
The 4 scheduler jobs.

Each job is a top-level function. Each opens its own DB session and writes a
SchedulerJobRun row to record what happened. Per-item failures inside a job
are caught and logged so one bad article/ticker doesn't poison the whole run.
"""
import logging
from datetime import datetime

from src.brain.news_ingestion import ingest_all
from src.brain.orchestrator import run_brain_for_article
from src.data.database import (
    BrainCall, SessionLocal, SchedulerJobRun,
)
from src.scheduler import sectors as sector_module


logger = logging.getLogger(__name__)


def news_poll_job():
    """Pull from all news sources -> run brain on each -> tag emitted calls with sector."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="news_poll")
    db.add(run); db.commit()
    try:
        articles = ingest_all(db)
        emitted_total = 0
        for article in articles:
            try:
                ids = run_brain_for_article(article, db)
                for cid in ids:
                    call = db.query(BrainCall).filter_by(call_id=cid).one()
                    call.sector = sector_module.sector_for_ticker(call.ticker)
                    # generated_by stays default 'news_event'
                db.commit()
                emitted_total += len(ids)
            except Exception as e:
                logger.exception(f"article {article.article_id} failed: {e}")
                # Continue with next article.
        run.status = "success"
        run.summary = f"{len(articles)} articles, {emitted_total} calls emitted"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("news_poll fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def proactive_scan_job():
    """Stub — implemented in Task 5."""
    pass


def thesis_expiry_job():
    """Stub — implemented in Task 6."""
    pass


def cache_cleanup_job():
    """Stub — implemented in Task 6."""
    pass
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_news_poll_job.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add src/scheduler/jobs.py tests/unit/test_news_poll_job.py
git commit -m "feat(scheduler): implement news_poll job with sector tagging"
```

---

## Task 5: proactive_scan_job

**Files:**
- Modify: `src/scheduler/jobs.py` (replace `proactive_scan_job` stub)
- Create: `tests/unit/test_proactive_scan_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_proactive_scan_job.py`:

```python
"""Tests for the proactive_scan job."""
from unittest.mock import MagicMock
from uuid import uuid4

from src.data.database import BrainCall, SchedulerJobRun
from src.scheduler.jobs import proactive_scan_job


def test_proactive_scan_emits_per_active_sector(in_memory_db, monkeypatch):
    """For each active sector, run MarketScanner over its tickers and emit calls."""
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT", "Energy"],
    )

    # Fake MarketScanner: pretend each sector has 1 ticker and each yields a strong BUY
    fake_scan_results = {
        "IT":     [{"ticker": "TCS.NS",     "final_score": 7.5, "recommendation": "BUY",
                    "trend": "Bullish", "reasoning": "tech strong"}],
        "Energy": [{"ticker": "RELIANCE.NS","final_score": 7.0, "recommendation": "BUY",
                    "trend": "Bullish", "reasoning": "energy strong"}],
    }

    def fake_market_scanner_factory(tickers):
        sector = "IT" if "TCS.NS" in tickers else "Energy"
        m = MagicMock()
        m.run_scan = MagicMock(return_value=fake_scan_results[sector])
        return m

    monkeypatch.setattr(
        "src.scheduler.jobs.MarketScanner",
        fake_market_scanner_factory,
    )
    # Sector→tickers lookup: stub to return small lists
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS"] if s == "IT" else ["RELIANCE.NS"],
    )

    proactive_scan_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 2
    by_ticker = {r.ticker: r for r in rows}
    assert by_ticker["TCS.NS"].generated_by == "proactive"
    assert by_ticker["TCS.NS"].sector == "IT"
    assert by_ticker["RELIANCE.NS"].generated_by == "proactive"
    assert by_ticker["RELIANCE.NS"].sector == "Energy"


def test_proactive_scan_records_per_sector_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT"],
    )
    fake_scanner = MagicMock()
    fake_scanner.run_scan = MagicMock(return_value=[])
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS", "INFY.NS"],
    )

    proactive_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="proactive_scan").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "IT: 0 calls" in runs[0].summary


def test_proactive_scan_partial_on_per_sector_failure(in_memory_db, monkeypatch):
    """If one sector fails but others succeed, status is 'partial'."""
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT", "Energy"],
    )

    def fake_market_scanner_factory(tickers):
        m = MagicMock()
        if "RELIANCE.NS" in tickers:
            m.run_scan = MagicMock(side_effect=RuntimeError("yfinance throttle"))
        else:
            m.run_scan = MagicMock(return_value=[])
        return m

    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", fake_market_scanner_factory)
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS"] if s == "IT" else ["RELIANCE.NS"],
    )

    proactive_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="proactive_scan").all()
    assert runs[0].status == "partial"
    assert "Energy" in runs[0].summary
    assert "failed" in runs[0].summary.lower()
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_proactive_scan_job.py -v
```

Expected: tests fail because `proactive_scan_job` is a stub and `_tickers_for_sector` doesn't exist.

- [ ] **Step 3: Implement proactive_scan_job + helper**

In `src/scheduler/jobs.py`, replace the `proactive_scan_job` stub and add the `_tickers_for_sector` helper. Add these imports at the top with the others:

```python
from src.agents.market_scanner import MarketScanner
from src.scheduler.sectors import (
    get_active_sectors, sector_for_ticker, TICKER_TO_SECTOR,
)
```

Add `_tickers_for_sector` helper and replace `proactive_scan_job`:

```python
def _tickers_for_sector(sector: str) -> list[str]:
    """Return all tickers in TICKER_TO_SECTOR mapped to this sector."""
    return [t for t, s in TICKER_TO_SECTOR.items() if s == sector]


def _emit_proactive_call(db, scan_result: dict, sector: str) -> None:
    """Persist a proactive-scan result as a BrainCall row.

    scan_result shape (from MarketScanner.run_scan):
      {ticker, final_score, recommendation, trend, reasoning, ...}
    """
    import json
    from uuid import uuid4
    import time

    rec = scan_result
    call_id = uuid4().hex
    row = BrainCall(
        call_id=call_id,
        article_id=f"proactive-{sector}-{int(time.time())}",  # Synthetic article_id
        ticker=rec["ticker"],
        direction=rec.get("recommendation", "HOLD"),
        entry_price="market",
        entry_window="next session open",
        time_horizon_days=10,
        reasoning=rec.get("reasoning", ""),
        tier_depth=1,
        tier_conflict="Confirmed",  # Proactive scans are technicals-driven
        conviction=min(1.0, rec.get("final_score", 5.0) / 10.0),
        ripple_chain_json=json.dumps(["proactive sector scan"]),
        source_news_json="[]",
        per_asset_snapshot_json=json.dumps({
            "trend": rec.get("trend"),
            "final_score": rec.get("final_score"),
        }),
        thesis_id=uuid4().hex,
        emit_market_state="closed",
        data_freshness="from_close",
        hour_bucket=int(time.time() // 3600),
        sector=sector,
        generated_by="proactive",
    )
    db.add(row)
    db.commit()


def proactive_scan_job():
    """For each active sector, run MarketScanner and emit BUY/SELL calls."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="proactive_scan")
    db.add(run); db.commit()
    summaries: list[str] = []
    had_failure = False
    try:
        active = get_active_sectors(db)
        for sector in active:
            tickers = _tickers_for_sector(sector)
            if not tickers:
                summaries.append(f"{sector}: 0 tickers")
                continue
            try:
                scanner = MarketScanner(tickers)
                results = scanner.run_scan() or []
                emitted = 0
                for r in results:
                    if r.get("recommendation") in ("BUY", "SELL") \
                       and r.get("final_score", 5.0) >= 6.5:
                        _emit_proactive_call(db, r, sector)
                        emitted += 1
                summaries.append(f"{sector}: {emitted} calls")
            except Exception as e:
                logger.exception(f"proactive scan for {sector} failed: {e}")
                summaries.append(f"{sector}: failed ({e})")
                had_failure = True
        run.status = "partial" if had_failure else "success"
        run.summary = "; ".join(summaries) if summaries else "no active sectors"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("proactive_scan fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_proactive_scan_job.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/scheduler/jobs.py tests/unit/test_proactive_scan_job.py
git commit -m "feat(scheduler): implement proactive_scan job with per-sector iteration"
```

---

## Task 6: Cleanup jobs (thesis_expiry + cache_cleanup)

**Files:**
- Modify: `src/scheduler/jobs.py` (replace both cleanup stubs)
- Create: `tests/unit/test_cleanup_jobs.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_cleanup_jobs.py`:

```python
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
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_cleanup_jobs.py -v
```

Expected: tests fail because both jobs are stubs.

- [ ] **Step 3: Implement both cleanup jobs**

In `src/scheduler/jobs.py`, add this import at the top with the others:

```python
from datetime import timedelta

from src.data.database import (
    ActiveThesis, BrainRunLog, PerAssetSnapshotCache, UniverseNomination,
)
```

Replace both stubs:

```python
def thesis_expiry_job():
    """Mark open theses past expires_at as 'expired'."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="thesis_expiry")
    db.add(run); db.commit()
    try:
        now = datetime.utcnow()
        rows = (db.query(ActiveThesis)
                  .filter(ActiveThesis.status == "open",
                          ActiveThesis.expires_at < now)
                  .all())
        for r in rows:
            r.status = "expired"
            r.closed_at = now
        db.commit()
        run.status = "success"
        run.summary = f"{len(rows)} theses expired"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("thesis_expiry fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def cache_cleanup_job():
    """Delete stale per_asset_snapshots, universe_nominations, brain_run_log rows."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="cache_cleanup")
    db.add(run); db.commit()
    try:
        now = datetime.utcnow()
        snap_cutoff = now - timedelta(days=7)
        nom_cutoff = now - timedelta(days=60)
        log_cutoff = now - timedelta(days=30)

        snap_n = (db.query(PerAssetSnapshotCache)
                    .filter(PerAssetSnapshotCache.as_of < snap_cutoff)
                    .delete(synchronize_session=False))
        nom_n = (db.query(UniverseNomination)
                   .filter(UniverseNomination.validated_at < nom_cutoff)
                   .delete(synchronize_session=False))
        log_n = (db.query(BrainRunLog)
                   .filter(BrainRunLog.timestamp < log_cutoff)
                   .delete(synchronize_session=False))
        db.commit()

        run.status = "success"
        run.summary = f"snapshots={snap_n} nominations={nom_n} run_log={log_n}"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("cache_cleanup fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_cleanup_jobs.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/scheduler/jobs.py tests/unit/test_cleanup_jobs.py
git commit -m "feat(scheduler): implement thesis_expiry and cache_cleanup jobs"
```

---

## Task 7: REST routes — `/scheduler/*`

**Files:**
- Create: `src/scheduler/routes.py`
- Create: `tests/unit/test_scheduler_routes.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_scheduler_routes.py`:

```python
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
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_scheduler_routes.py -v
```

Expected: ImportError on `src.scheduler.routes`.

- [ ] **Step 3: Implement routes.py**

Write `src/scheduler/routes.py`:

```python
"""FastAPI router for /scheduler/* endpoints."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc

from src.data.database import (
    ActiveSector, SchedulerJobRun, SessionLocal,
)
from src.scheduler.scheduler import get_scheduler, is_embedded_in_api
from src.scheduler.sectors import (
    available_sectors, get_active_sectors, set_active_sectors,
)


router = APIRouter(prefix="/scheduler", tags=["Scheduler"])


class ActiveSectorsRequest(BaseModel):
    active: list[str]


@router.get("/status")
def get_status():
    """Snapshot of scheduler state, jobs, and active sectors."""
    sched = get_scheduler()
    db = SessionLocal()
    try:
        active = get_active_sectors(db)
        # Pull last_run/last_status from the most recent SchedulerJobRun per job
        last_run_by_job: dict[str, SchedulerJobRun] = {}
        runs = (db.query(SchedulerJobRun)
                  .order_by(desc(SchedulerJobRun.started_at))
                  .limit(50).all())
        for r in runs:
            if r.job_name not in last_run_by_job:
                last_run_by_job[r.job_name] = r

        jobs_out = []
        if sched is not None:
            for j in sched.get_jobs():
                last = last_run_by_job.get(j.id)
                jobs_out.append({
                    "id": j.id,
                    "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
                    "last_run": last.started_at.isoformat() if last else None,
                    "last_status": last.status if last else None,
                })
        return {
            "scheduler_running": sched is not None,
            "embedded_in_api": is_embedded_in_api(),
            "jobs": jobs_out,
            "active_sectors": active,
        }
    finally:
        db.close()


@router.get("/runs")
def get_runs(
    since: Optional[str] = Query(None, description="ISO-8601 timestamp"),
    job: Optional[str] = Query(None),
    limit: int = Query(50, le=500),
):
    """Paginated job-run history."""
    db = SessionLocal()
    try:
        q = db.query(SchedulerJobRun)
        if since:
            try:
                cutoff = datetime.fromisoformat(since)
                q = q.filter(SchedulerJobRun.started_at >= cutoff)
            except ValueError:
                raise HTTPException(400, f"invalid 'since' timestamp: {since}")
        if job:
            q = q.filter(SchedulerJobRun.job_name == job)
        rows = q.order_by(desc(SchedulerJobRun.started_at)).limit(limit).all()
        return {
            "runs": [{
                "id": r.id, "job_name": r.job_name,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "status": r.status, "summary": r.summary, "error": r.error,
            } for r in rows],
            "count": len(rows),
        }
    finally:
        db.close()


@router.get("/active-sectors")
def get_active_sectors_endpoint():
    """Current active sector list + the canonical available list."""
    db = SessionLocal()
    try:
        return {
            "active": get_active_sectors(db),
            "available": available_sectors(),
        }
    finally:
        db.close()


@router.put("/active-sectors")
def put_active_sectors(req: ActiveSectorsRequest):
    """Replace active sector list. Validates against canonical list."""
    db = SessionLocal()
    try:
        try:
            set_active_sectors(req.active, db)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {
            "active": get_active_sectors(db),
            "updated_at": datetime.utcnow().isoformat(),
        }
    finally:
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_scheduler_routes.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add src/scheduler/routes.py tests/unit/test_scheduler_routes.py
git commit -m "feat(scheduler): add /scheduler/* REST endpoints"
```

---

## Task 8: Wire scheduler into FastAPI app + worker entrypoint

**Files:**
- Modify: `src/main.py`
- Create: `src/scheduler/worker.py`

- [ ] **Step 1: Modify src/main.py — register router and add startup hook**

Open `src/main.py`. Find the existing `@app.on_event("startup")` decorator (around line 60). Modify it to also start the scheduler, and add a shutdown hook:

```python
@app.on_event("startup")
def on_startup():
    """Initialize database and start the brain scheduler."""
    import os
    init_db()
    if os.getenv("APP_DISABLE_SCHEDULER") == "1":
        return
    from src.scheduler.scheduler import start as start_scheduler
    start_scheduler(embedded_in_api=True)


@app.on_event("shutdown")
def on_shutdown():
    """Cleanly shut down the scheduler."""
    from src.scheduler.scheduler import stop as stop_scheduler
    stop_scheduler()
```

Find the existing `app.include_router(...)` calls (just below the CORS middleware). Add the scheduler router:

```python
from src.scheduler.routes import router as scheduler_router
app.include_router(scheduler_router)
```

Also update the root `/` endpoint's "endpoints" dict to mention the new ones (find the existing `endpoints` dict in the `root()` function and add):

```python
"scheduler_status": "GET /scheduler/status",
"scheduler_runs": "GET /scheduler/runs",
"active_sectors": "GET/PUT /scheduler/active-sectors",
```

- [ ] **Step 2: Verify main.py imports cleanly**

```bash
python -c "from src.main import app; routes = [r.path for r in app.routes]; print('scheduler endpoints:', sorted(set(p for p in routes if p.startswith('/scheduler'))))"
```

Expected: prints `scheduler endpoints: ['/scheduler/active-sectors', '/scheduler/runs', '/scheduler/status']`.

- [ ] **Step 3: Implement worker.py**

Write `src/scheduler/worker.py`:

```python
"""
Standalone worker entrypoint.

Usage:
    python -m src.scheduler.worker

Runs the scheduler as a foreground process. FastAPI is NOT started by this
entrypoint — use `uvicorn src.main:app` separately if you want the API too,
but pass APP_DISABLE_SCHEDULER=1 to suppress the embedded scheduler in that
case (so you don't have two schedulers fighting over the same DB).
"""
import logging
import signal
import time

from src.data.database import init_db
from src.scheduler.scheduler import start, stop


logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main():
    init_db()
    sched = start(embedded_in_api=False)
    logger.info("Scheduler started in worker mode. Jobs:")
    for j in sched.get_jobs():
        logger.info(f"  {j.id}  next_run={j.next_run_time}")
    logger.info("Press Ctrl-C to stop.")

    # Install signal handlers for graceful shutdown
    def _shutdown(signum, frame):
        logger.info("Shutdown signal received, stopping scheduler...")
        stop()
        logger.info("Stopped.")
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        _shutdown(None, None)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Verify worker.py imports cleanly (without actually starting)**

```bash
python -c "from src.scheduler.worker import main; print('worker import ok')"
```

Expected: prints `worker import ok`.

- [ ] **Step 5: Run the full unit suite to confirm no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: ~75 unit tests pass (Phase 1's 49 + Phase 2's ~26).

- [ ] **Step 6: Commit**

```bash
git add src/main.py src/scheduler/worker.py
git commit -m "feat(scheduler): wire scheduler into FastAPI startup + add standalone worker entrypoint"
```

---

## Task 9: Integration tests — e2e + persistence

**Files:**
- Create: `tests/integration/test_phase2_news_poll_e2e.py`
- Create: `tests/integration/test_phase2_proactive_scan_e2e.py`
- Create: `tests/integration/test_active_sectors_persistence.py`

- [ ] **Step 1: Write end-to-end news_poll test**

Write `tests/integration/test_phase2_news_poll_e2e.py`:

```python
"""End-to-end: news_poll job should run the brain and tag emitted calls with sector."""
import json
from unittest.mock import patch

import pytest

from src.brain.schemas import Article
from src.data.database import BrainCall, ProcessedArticle
from src.scheduler.jobs import news_poll_job


SAMPLE_RIPPLE = json.dumps({
    "event": "TCS Q4 results beat estimates",
    "tier_1": [{"asset_hint": "TCS.NS", "direction": "BUY",
                "conviction": 0.85, "reasoning": "Earnings beat"}],
    "tier_2": [], "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {}, "fundamental": {"score": 7.0},
    "technical": {"score": 7.5, "trend": "Bullish"},
    "trend": {}, "news": {},
    "recommendation": {"decision": "BUY", "final_score": 7.2},
}


@pytest.mark.integration
def test_news_poll_e2e_tags_tcs_call_with_it_sector(in_memory_db, patched_llm, monkeypatch):
    patched_llm.set_default(SAMPLE_RIPPLE)

    article = Article(
        article_id="e2e-tcs", source="rss-test",
        title="TCS Q4 results beat estimates",
        url="u", published_at="t", summary="",
    )
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [article])

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check",
                   return_value=(True, 5_00_00_000)):
            news_poll_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].ticker == "TCS.NS"
    assert calls[0].sector == "IT"
    assert calls[0].generated_by == "news_event"

    # Article was marked processed
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="e2e-tcs").one()
```

- [ ] **Step 2: Write end-to-end proactive_scan test**

Write `tests/integration/test_phase2_proactive_scan_e2e.py`:

```python
"""End-to-end: proactive_scan should emit BrainCall rows tagged generated_by='proactive'."""
from unittest.mock import MagicMock

import pytest

from src.data.database import ActiveSector, BrainCall
from src.scheduler.jobs import proactive_scan_job


@pytest.mark.integration
def test_proactive_scan_e2e_emits_for_active_it_sector(in_memory_db, monkeypatch):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    # Fake MarketScanner returning a strong BUY for INFY
    fake_scanner = MagicMock()
    fake_scanner.run_scan.return_value = [
        {"ticker": "INFY.NS", "final_score": 7.5,
         "recommendation": "BUY", "trend": "Bullish",
         "reasoning": "Strong technicals + earnings momentum"}
    ]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)

    proactive_scan_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1
    assert rows[0].ticker == "INFY.NS"
    assert rows[0].sector == "IT"
    assert rows[0].generated_by == "proactive"
    assert rows[0].direction == "BUY"
```

- [ ] **Step 3: Write active-sectors persistence test**

Write `tests/integration/test_active_sectors_persistence.py`:

```python
"""Verify active sectors survive a scheduler restart (they live in DB)."""
import pytest

from src.data.database import ActiveSector
from src.scheduler.sectors import (
    set_active_sectors, get_active_sectors,
    seed_active_sectors_if_empty,
)


@pytest.mark.integration
def test_active_sectors_persist_across_seed_calls(in_memory_db):
    """User sets ['Banking']; subsequent seed-if-empty must NOT clobber it."""
    set_active_sectors(["Banking"], in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]

    # Simulate a scheduler restart calling seed_active_sectors_if_empty
    seed_active_sectors_if_empty(in_memory_db)

    # User's choice survived
    assert get_active_sectors(in_memory_db) == ["Banking"]


@pytest.mark.integration
def test_seed_only_runs_when_table_empty(in_memory_db):
    seed_active_sectors_if_empty(in_memory_db)
    seeded = sorted(get_active_sectors(in_memory_db))
    assert seeded == ["Commodities", "Energy", "IT"]

    # Run again — no change
    seed_active_sectors_if_empty(in_memory_db)
    assert sorted(get_active_sectors(in_memory_db)) == seeded
```

- [ ] **Step 4: Run all integration tests**

```bash
python -m pytest tests/integration/ -v
```

Expected: 8 passed (5 from Phase 1 + 3 new).

- [ ] **Step 5: Commit**

```bash
git add tests/integration/test_phase2_news_poll_e2e.py tests/integration/test_phase2_proactive_scan_e2e.py tests/integration/test_active_sectors_persistence.py
git commit -m "test(scheduler): add Phase 2 e2e and persistence integration tests"
```

---

## Task 10: Cost regression test

**Files:**
- Create: `tests/cost/test_proactive_scan_cost.py`

- [ ] **Step 1: Write cost test**

Write `tests/cost/test_proactive_scan_cost.py`:

```python
"""
Cost regression for proactive_scan: 50 IT tickers should produce <= 250 LLM calls.

Each ticker triggers run_analysis() which makes ~4 LLM calls. 50 * 4 = 200,
+ 50 headroom = 250 cap.

Here we mock MarketScanner entirely so the count is 0 — the test catches
regressions where someone introduces extra LLM calls in the proactive path.
"""
from unittest.mock import patch, MagicMock

import pytest

from src.data.database import ActiveSector
from src.scheduler.jobs import proactive_scan_job


@pytest.mark.cost
def test_proactive_scan_under_250_calls(in_memory_db, patched_llm, monkeypatch):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    # 50 fake IT tickers (we patch MarketScanner so the actual tickers don't matter)
    fake_scanner = MagicMock()
    fake_scanner.run_scan.return_value = [
        {"ticker": f"FAKE{i}.NS", "final_score": 6.0,
         "recommendation": "HOLD",  # Below the 6.5 emit threshold -> no DB writes
         "trend": "Sideways", "reasoning": "x"}
        for i in range(50)
    ]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)
    monkeypatch.setattr("src.scheduler.jobs._tickers_for_sector",
                        lambda s: [f"FAKE{i}.NS" for i in range(50)])

    proactive_scan_job()

    assert len(patched_llm.calls) <= 250, (
        f"proactive_scan made {len(patched_llm.calls)} LLM calls; "
        f"expected <= 250"
    )
    print(f"\n[cost] proactive_scan over 50 tickers -> {len(patched_llm.calls)} brain LLM calls")
```

- [ ] **Step 2: Run**

```bash
python -m pytest tests/cost/ -v -s
```

Expected: 2 passed (Phase 1's `test_30_articles_stay_under_budget` + this new one).

- [ ] **Step 3: Commit**

```bash
git add tests/cost/test_proactive_scan_cost.py
git commit -m "test(scheduler): add cost regression for proactive_scan"
```

---

## Final verification

Run the full suite:

```bash
python -m pytest tests/ --ignore=tests/cost -q
```

Expected:
- ~75 unit tests pass
- ~8 integration tests pass
- 4 LLM regression tests skipped
- 3 property tests pass
- **Total: ~86 passed, 4 skipped**

Cost regression separately (slow):

```bash
python -m pytest tests/cost/ -v -s
```

Expected: 2 passed.

### Manual smoke

```bash
# 1. Boot the API (scheduler starts embedded by default)
uvicorn src.main:app
# In another terminal:

# 2. Status
curl http://localhost:8000/scheduler/status
# Expect: scheduler_running=true, embedded_in_api=true, 4 jobs registered

# 3. Active sectors round-trip
curl http://localhost:8000/scheduler/active-sectors
curl -X PUT http://localhost:8000/scheduler/active-sectors \
  -H "Content-Type: application/json" -d '{"active": ["IT", "Banking"]}'
curl http://localhost:8000/scheduler/active-sectors
# Expect last GET to show ["IT", "Banking"]

# 4. Worker mode (instead of embedded — kill uvicorn first, then run separately)
APP_DISABLE_SCHEDULER=1 uvicorn src.main:app &       # API only
python -m src.scheduler.worker                       # Scheduler only
# Tail stdout, observe one news_poll cycle within 15 min
```

### Definition of done for Phase 2

- [ ] All 10 tasks above committed.
- [ ] `python -m pytest tests/ --ignore=tests/cost` runs green.
- [ ] `uvicorn src.main:app` boots; `/scheduler/status` shows 4 jobs with IST `next_run` timestamps.
- [ ] `python -m src.scheduler.worker` runs the scheduler standalone and logs the 4 jobs.
- [ ] `PUT /scheduler/active-sectors {"active": ["IT"]}` followed by `GET` reflects the change.

Phase 3 (email + Excel ledger) and Phase 4 (derivatives + MF data) will read from `brain_calls` (now sector-tagged) and `active_sectors`. They do not modify Phase 2's logic.

---

## Out of scope (per spec)

- Email notifier (Phase 3)
- Excel paper-trade ledger (Phase 3)
- Derivatives + MF data (Phase 4)
- Frontend React UI
- Multi-process worker / horizontal scaling
- Alembic migrations (still using `Base.metadata.create_all`)
- Hidden manual job-trigger debug endpoint (defer; can add cheaply later)
