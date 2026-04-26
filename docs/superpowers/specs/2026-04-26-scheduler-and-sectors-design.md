# Scheduler + Sector Universes — Design Spec (Phase 2)

**Status:** Approved (pending user review)
**Phase:** 2 of 4
**Date:** 2026-04-26
**Builds on:** Phase 1 — `docs/superpowers/specs/2026-04-26-cross-asset-reasoning-design.md`

---

## Context

Phase 1 built the brain — a per-news-event reasoning engine that emits BUY/SELL/REVERSE calls into `brain_calls`. But nothing runs the brain on a schedule, and nothing scopes it to a sector. To realize the user's stated end-state (24/7 autonomous research targeted at chosen sectors like IT or commodities), Phase 2 adds:

1. A **scheduler** that runs the brain continuously (event-driven on news, plus a daily per-sector batch).
2. A **sector model** so calls can be tagged, filtered, and grouped (essential for Phase 3 email + Phase 4 portfolio split).
3. A **proactive sector scan** that runs the existing `MarketScanner` over each active sector's tickers daily — captures strong technicals when there's no news catalyst.
4. **Observability** (status + run-history endpoints) so the user can see what the autonomous system is doing without `tail -f`-ing logs.

This is the loop that makes the Phase 1 brain useful. Phases 3 (email + Excel ledger) and 4 (derivatives + mutual funds) consume from `brain_calls` and `active_sectors`.

---

## Design decisions (locked-in)

| # | Decision | Choice |
|---|---|---|
| 1 | What "sector" means | **Hybrid (B+C):** every emitted call is tagged with a sector for downstream filtering, AND a daily proactive scan runs `MarketScanner` over each active sector's tickers |
| 2 | Cadence | **Balanced:** news_poll every 15 min · proactive_scan daily at 16:00 IST (post-market-close) · thesis_expiry daily at 04:00 IST · cache_cleanup daily at 04:30 IST |
| 3 | Where scheduler runs | **Same code, dual entry points:** default embedded in FastAPI startup hook; production can use `python -m src.scheduler.worker` to run as a separate process |
| 4 | Sector taxonomy | **JSON map + DB-backed active list + REST API:** ticker→sector lives in `sectors.json` (static reference data); active sectors live in `active_sectors` table editable via `PUT /scheduler/active-sectors` |
| 5 | Observability | **REST endpoints + IST timezone:** `GET /scheduler/status` (snapshot) + `GET /scheduler/runs` (history). All cron schedules expressed in IST |

---

## Architecture

### Module layout

```
src/scheduler/
├── __init__.py
├── scheduler.py             # APScheduler BackgroundScheduler factory + start()/stop()
├── jobs.py                  # The 4 job functions
├── sectors.py               # sector_for_ticker() + active-sector queries
├── routes.py                # FastAPI router mounted at /scheduler
└── worker.py                # `python -m src.scheduler.worker` entrypoint

src/brain/universe_data/
└── sectors.json             # NEW: ticker → sector mapping + canonical sector list
```

### Two ways to start the scheduler

1. **Embedded** (default for dev): `uvicorn src.main:app` — FastAPI's `on_event("startup")` calls `scheduler.start()`. Single process.
2. **Separate worker** (production): `python -m src.scheduler.worker` — same `start()` function, but blocks the foreground; FastAPI runs separately and just serves the status endpoints.

Both call the same `scheduler.start()`. No logic duplication. The `embedded_in_api` field of `/scheduler/status` reports which mode is active.

### Integration with Phase 1

| Component | Reused as |
|---|---|
| `src.brain.news_ingestion.ingest_all(db)` | Source for the `news_poll` job |
| `src.brain.orchestrator.run_brain_for_article(article, db)` | Per-article processor inside `news_poll` |
| `src.agents.market_scanner.MarketScanner(tickers).run_scan()` | Engine for `proactive_scan` (existing code, unchanged) |
| `src.data.database.SessionLocal` | Same session factory; new tables join the existing `Base.metadata` |

Phase 1 code is untouched except for **two new columns** on `brain_calls` (`sector`, `generated_by`). All existing Phase 1 tests continue to pass.

### Data layer changes (in `src/data/database.py`)

```python
# NEW columns on existing BrainCall:
sector       = Column(String, index=True, nullable=True)
generated_by = Column(String, default='news_event')   # 'news_event' | 'proactive'

# NEW table: which sectors are currently active
class ActiveSector(Base):
    __tablename__ = "active_sectors"

    sector     = Column(String, primary_key=True)
    enabled    = Column(Boolean, default=True)
    enabled_at = Column(DateTime, default=datetime.utcnow)

# NEW table: scheduler job-run history (separate from brain_run_log,
# which is per-node within a single brain invocation)
class SchedulerJobRun(Base):
    __tablename__ = "scheduler_job_runs"

    id           = Column(Integer, primary_key=True, autoincrement=True)
    job_name     = Column(String, index=True)
    started_at   = Column(DateTime, default=datetime.utcnow)
    finished_at  = Column(DateTime, nullable=True)
    status       = Column(String)                    # 'success' | 'partial' | 'error'
    summary      = Column(Text)                      # human-readable e.g. "8 articles, 14 calls emitted"
    error        = Column(Text, nullable=True)       # stack trace on whole-job failure
```

---

## The 4 jobs

| Job | Cadence (IST) | Purpose | Cost (LLM) |
|---|---|---|---|
| `news_poll` | every 15 min | Pull from RSS+GDELT+NSE → run brain on each new article → tag each emitted call with sector | ~30 calls/day |
| `proactive_scan` | daily 16:00 | Per active sector: run `MarketScanner` over tickers → emit `generated_by='proactive'` calls | ~200 calls / active sector / day |
| `thesis_expiry` | daily 04:00 | Mark `active_theses` past `expires_at` as `status='expired'` | 0 (DB only) |
| `cache_cleanup` | daily 04:30 | Delete `per_asset_snapshots` > 7d, `universe_nominations` > 60d, `brain_run_log` > 30d | 0 (DB only) |

### Skeleton for each job

All four live in `src/scheduler/jobs.py` and share this shape:

```python
def news_poll_job():
    db = SessionLocal()
    run = SchedulerJobRun(job_name='news_poll')
    db.add(run); db.commit()
    try:
        articles = news_ingestion.ingest_all(db)
        emitted_total = 0
        for article in articles:
            try:
                ids = orchestrator.run_brain_for_article(article, db)
                # Phase 2 addition: tag each emitted call with sector
                for cid in ids:
                    call = db.query(BrainCall).filter_by(call_id=cid).one()
                    call.sector = sectors.sector_for_ticker(call.ticker)
                    # generated_by stays default 'news_event'
                db.commit()
                emitted_total += len(ids)
            except Exception as e:
                logger.exception(f"article {article.article_id} failed: {e}")
                # One bad article doesn't poison the batch; continue.
        run.status = 'success'
        run.summary = f"{len(articles)} articles, {emitted_total} calls emitted"
    except Exception as e:
        run.status = 'error'
        run.error = str(e)
        logger.exception("news_poll fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

`proactive_scan_job` follows the same pattern but iterates active sectors → runs `MarketScanner` per sector → tags each emitted call with `generated_by='proactive'` and the sector.

### Job retry & error policy

- **Per-article failure inside `news_poll`:** caught, logged, continue. Article remains unprocessed → next poll picks it up.
- **Whole-job failure** (e.g., DB connection lost): caught, logged with stack trace to `scheduler_job_runs.error`. APScheduler does **not** auto-retry; next scheduled invocation runs normally.
- **Per-ticker failure inside `proactive_scan`:** caught, logged, next ticker. Per-sector summary records partial success.
- **Job overruns its window** (e.g., news_poll takes 20 min, next would fire at +15 min): APScheduler config uses `coalesce=True` + `max_instances=1`. Late runs are skipped, not queued. Acceptable for v1.

### Sector tagging logic

`sector_for_ticker(ticker)` in `src/scheduler/sectors.py`:

- **NIFTY ticker** → mapped sector from `sectors.json`
- **MCX symbol** (matches `MCX_*` regex) → `'Commodities'`
- **Off-list ticker** (passed nominate-and-validate gate) → `'Other'`

---

## REST endpoints

Mounted under `/scheduler` via `src/scheduler/routes.py`, registered in `src/main.py`.

### `GET /scheduler/status`

```json
{
  "scheduler_running": true,
  "embedded_in_api": true,
  "jobs": [
    {"id": "news_poll",       "next_run": "2026-04-26T12:15:00+05:30", "last_run": "2026-04-26T12:00:00+05:30", "last_status": "success"},
    {"id": "proactive_scan",  "next_run": "2026-04-26T16:00:00+05:30", "last_run": "2026-04-25T16:00:00+05:30", "last_status": "success"},
    {"id": "thesis_expiry",   "next_run": "2026-04-27T04:00:00+05:30", "last_run": "2026-04-26T04:00:00+05:30", "last_status": "success"},
    {"id": "cache_cleanup",   "next_run": "2026-04-27T04:30:00+05:30", "last_run": "2026-04-26T04:30:00+05:30", "last_status": "success"}
  ],
  "active_sectors": ["IT", "Energy", "Commodities"]
}
```

### `GET /scheduler/runs?since=<iso>&job=<name>&limit=50`

Paginated history from `scheduler_job_runs`. All filters optional.

```json
{
  "runs": [
    {"id": 142, "job_name": "news_poll",      "started_at": "...", "finished_at": "...",
     "status": "success", "summary": "8 articles, 14 calls emitted", "error": null},
    {"id": 141, "job_name": "proactive_scan", "started_at": "...", "finished_at": "...",
     "status": "partial",  "summary": "IT: 12 calls; Energy: 8 calls; Pharma: failed (yfinance throttle)", "error": null}
  ],
  "count": 2
}
```

### `GET /scheduler/active-sectors`

```json
{
  "active":    ["IT", "Energy", "Commodities"],
  "available": ["IT", "Banking", "Energy", "Pharma", "Auto", "Metals", "FMCG",
                "Telecom", "Utilities", "Cement", "Capital Goods", "Consumer Durables",
                "Insurance", "Retail", "Aviation", "Commodities", "Other"]
}
```

### `PUT /scheduler/active-sectors`

- **Request:** `{"active": ["IT", "Banking"]}`
- **Response:** `{"active": ["IT", "Banking"], "updated_at": "2026-04-26T12:30:00+05:30"}`
- **Validation:** every sector in request must be in `available`. Unknown → HTTP 400.
- **Atomicity:** request replaces the entire active list (idempotent).

### Initialization

On first scheduler startup, if `active_sectors` table is empty, seed it with `["IT", "Energy", "Commodities"]` — sensible default that covers the user's stated examples plus an Indian flagship sector.

---

## `src/brain/universe_data/sectors.json`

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

MCX symbols don't need entries — `sector_for_ticker()` returns `'Commodities'` for any ticker matching `MCX_*`. Off-list tickers (from the nominate-and-validate path) return `'Other'`.

---

## Testing strategy

### `tests/unit/`
- **`test_sectors.py`** — table-driven for `sector_for_ticker()`: NIFTY tickers (mapped sector), MCX symbols (`'Commodities'`), unknown tickers (`'Other'`).
- **`test_news_poll_job.py`** — fake `ingest_all` returning 3 articles, fake `run_brain_for_article` returning call_ids, assert: each call gets sector tagged, `SchedulerJobRun` row created with `status='success'` and correct summary.
- **`test_proactive_scan_job.py`** — patch `MarketScanner.run_scan`, set 2 active sectors, assert: 2 sub-runs, each emits with `generated_by='proactive'` and correct sector tag.
- **`test_thesis_expiry_job.py`** — seed 3 theses (1 expired, 2 active), assert exactly 1 → `status='expired'`.
- **`test_cache_cleanup_job.py`** — seed `per_asset_snapshots` with mixed timestamps, assert only entries > 7d old are deleted.
- **`test_scheduler_routes.py`** — FastAPI `TestClient` on all 4 endpoints; assert response shapes; PUT with invalid sector → 400.

### `tests/integration/`
- **`test_phase2_news_poll_e2e.py`** — feed a TCS article via patched ingest → assert resulting `BrainCall` has `sector='IT'`.
- **`test_phase2_proactive_scan_e2e.py`** — `active_sectors=["IT"]`, patch `run_analysis` to return strong BUY for INFY → assert `BrainCall` with `generated_by='proactive'`, `sector='IT'`, empty `source_news`.
- **`test_active_sectors_persistence.py`** — `PUT` new active list → restart `scheduler.start()` → assert active list survived in DB.

### `tests/cost/`
- **`test_proactive_scan_cost.py`** — 50 IT tickers, mocked LLM, assert ≤ 250 LLM calls (50 × 4 + headroom). Catches cost-blowout if someone changes the per-asset path.

### Out of scope
- Real APScheduler cron firing — we test job *functions* in isolation; trust APScheduler's cron parser.
- Multi-process worker scenarios — single-process for v1.
- Real Gemini / yfinance integration — same as Phase 1, gated behind `--use-real-llm` if added later.

---

## Verification (end-to-end)

After implementation, verify Phase 2 is complete:

```bash
# 1. All test layers green
pytest tests/unit/ tests/integration/ -v

# 2. Cost regression in budget
pytest tests/cost/ -v

# 3. Scheduler starts on uvicorn boot (embedded mode)
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expected: scheduler_running=true, embedded_in_api=true,
#           4 jobs registered with next_run timestamps in IST

# 4. Worker mode runs the same scheduler as a separate process
python -m src.scheduler.worker
# Tail stdout, observe one news_poll cycle within 15 min

# 5. Active sectors API round-trip
curl -X PUT http://localhost:8000/scheduler/active-sectors \
  -H "Content-Type: application/json" \
  -d '{"active": ["IT"]}'
curl http://localhost:8000/scheduler/active-sectors
# Expected: {"active": ["IT"], ...}

# 6. End-to-end: trigger a brain run via Phase 1 CLI, observe sector tag
python -m src.brain.cli --article-fixture tests/llm_regression/fixtures/articles/tcs_q4.json
sqlite3 test.db "SELECT ticker, direction, sector, generated_by FROM brain_calls ORDER BY timestamp DESC LIMIT 5;"
# Expected: TCS.NS row with sector='IT', generated_by='news_event'
```

### Definition of done for Phase 2

- All test layers green.
- `uvicorn src.main:app` boots; `/scheduler/status` shows 4 jobs registered with IST `next_run` timestamps.
- `python -m src.scheduler.worker` runs the same scheduler as a foreground process.
- `PUT /scheduler/active-sectors` followed by `GET` reflects the change.
- A manually triggered news_poll cycle produces sector-tagged `brain_calls` rows.

---

## Out of scope (deferred to later phases)

- **Email notifier** (Phase 3) — reads from `brain_calls`, formats per-call email
- **Excel paper-trade ledger** (Phase 3) — reads from `brain_calls`, tracks open positions, daily P&L
- **Derivatives + mutual fund data** (Phase 4) — expands the asset universe to options + AMFI NAV
- **Frontend React UI** — after backend complete, consumes `/scheduler/*` and `/brain/*` endpoints
- **Multi-process worker / horizontal scaling**
- **Alembic migrations** — schema changes still via `Base.metadata.create_all()`; introduce Alembic only when DB is non-trivial to recreate
- **Hidden debug endpoint to manually trigger jobs** (e.g., `POST /scheduler/jobs/news_poll/trigger`) — useful but not strictly required for Phase 2; can be added in implementation if cheap
