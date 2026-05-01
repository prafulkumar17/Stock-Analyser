# Positions Analysis Endpoint — Design Spec
**Date:** 2026-05-01

## Problem

There is no API endpoint to inspect open paper-trading positions. To see current positions a user must either email `ledger.xlsx` via `python send_ledger.py` or query the database directly. More importantly, there is no way to ask "does the original entry thesis still hold?" — the brain's reasoning is stored in `BrainCall` but never surfaced post-entry.

## Goal

Add a `POST /positions/analyse` endpoint that, for every open `PaperTrade`:

1. Runs a fresh `get_snapshot()` analysis (equity/option positions only)
2. Calls Gemini to compare the original entry thesis against current conditions
3. Returns a per-position verdict: `HOLD / EXIT / REVERSE`, updated conviction score, one-paragraph reasoning, and a bullet list of what changed

Because each position requires one full `run_analysis()` pipeline + one Gemini comparison call, the endpoint runs as a background job and exposes a polling endpoint.

---

## Architecture

### New files

| File | Purpose |
|---|---|
| `src/api/positions_routes.py` | FastAPI router — POST trigger + GET poll |
| `src/brain/position_analyser.py` | LLM comparison logic (one call per position) |

### Modified files

| File | Change |
|---|---|
| `src/data/database.py` | Add `PositionAnalysisRun` and `PositionAnalysisResult` ORM models |
| `src/main.py` | Import and register `positions_router` |

No changes to: scheduler, ledger writer, email system, brain pipeline, existing routes.

---

## Data Model

### `PositionAnalysisRun`
**Table:** `position_analysis_runs`

| Column | Type | Notes |
|---|---|---|
| `run_id` | String PK | UUID hex |
| `triggered_at` | DateTime | default utcnow |
| `status` | String | `pending → running → completed / error` |
| `total_positions` | Integer | snapshot at job start |
| `completed_positions` | Integer | incremented after each result is written |
| `error` | Text nullable | top-level job failure message |
| `finished_at` | DateTime nullable | set on completion or error |

### `PositionAnalysisResult`
**Table:** `position_analysis_results`

| Column | Type | Notes |
|---|---|---|
| `id` | Integer PK | autoincrement |
| `run_id` | String FK | → `position_analysis_runs.run_id` |
| `trade_id` | String | from `PaperTrade` (soft reference, no FK constraint) |
| `ticker` | String | |
| `direction` | String | BUY / SELL |
| `asset_class` | String | equity / mf / option |
| `entry_price` | Float | |
| `current_price` | Float nullable | at time of analysis |
| `unrealized_pnl_inr` | Float nullable | |
| `days_open` | Integer | |
| `original_conviction` | Float | from `BrainCall.conviction` |
| `updated_conviction` | Float nullable | LLM output (null for MF) |
| `action` | String nullable | `HOLD / EXIT / REVERSE` (null for MF) |
| `reasoning` | Text nullable | one-paragraph LLM output or original BrainCall reasoning for MF |
| `changes_json` | Text nullable | JSON list of bullet strings (null for MF) |
| `live_analysis` | String nullable | `null` for MF positions |
| `note` | String nullable | e.g. `"Re-analysis not supported for MF positions"` |
| `analysed_at` | DateTime nullable | |
| `error` | Text nullable | per-position failure; run continues on error |

**Schema migration:** `Base.metadata.create_all()` is called in `on_startup` via `init_db()`. Both tables are created automatically on next server restart — no manual migration required. Existing data is unaffected.

---

## API Endpoints

### `POST /positions/analyse`

Snapshots all open `PaperTrade` rows, creates a `PositionAnalysisRun`, spawns a background thread, and returns immediately.

**Response `202`:**
```json
{
  "job_id": "a3f9c2d1...",
  "status": "pending",
  "total_positions": 5,
  "triggered_at": "2026-05-01T10:00:00"
}
```

Returns `200 {"detail": "no open positions"}` if there are no open trades.

### `GET /positions/analyse/{job_id}`

Returns the run status and all results written so far. Safe to poll mid-run — partial results are returned as they complete. Results are ordered by `id` (insertion order — reflects completion order, not ticker order).

**Response `200`:**
```json
{
  "job_id": "a3f9c2d1...",
  "status": "running",
  "total_positions": 5,
  "completed_positions": 2,
  "triggered_at": "2026-05-01T10:00:00",
  "finished_at": null,
  "results": [
    {
      "trade_id": "abcd1234",
      "ticker": "RELIANCE.NS",
      "direction": "BUY",
      "asset_class": "equity",
      "entry_price": 2450.0,
      "current_price": 2510.0,
      "unrealized_pnl_inr": 600.0,
      "days_open": 12,
      "original_conviction": 0.82,
      "updated_conviction": 0.74,
      "action": "HOLD",
      "reasoning": "Revenue growth intact; RSI approaching overbought but thesis horizon is 30 days — hold.",
      "changes": [
        "Technical: RSI moved 65 → 72, approaching overbought territory",
        "News: Q4 earnings beat offset by crude price headwinds",
        "Fundamental: PE still below sector median, no change"
      ],
      "live_analysis": null,
      "note": null,
      "analysed_at": "2026-05-01T10:01:23",
      "error": null
    },
    {
      "trade_id": "ef567890",
      "ticker": "ABCMF001",
      "direction": "BUY",
      "asset_class": "mf",
      "entry_price": 45.2,
      "current_price": null,
      "unrealized_pnl_inr": null,
      "days_open": 5,
      "original_conviction": 0.77,
      "updated_conviction": null,
      "action": null,
      "reasoning": "<original BrainCall reasoning>",
      "changes": null,
      "live_analysis": null,
      "note": "Re-analysis not supported for MF positions",
      "analysed_at": "2026-05-01T10:00:01",
      "error": null
    }
  ]
}
```

Returns `404` if `job_id` is not found.

---

## Background Job Flow

```
POST handler
  1. Query all PaperTrade WHERE status='open', JOIN BrainCall on call_id
  2. Create PositionAnalysisRun(status='pending', total_positions=N)
  3. db.commit()
  4. spawn threading.Thread(target=_run_analysis_job, args=(run_id, positions_snapshot))
  5. return 202

_run_analysis_job(run_id, positions)
  1. Open own SessionLocal() — never share request-handler session
  2. Set run status → 'running', commit
  3. Build list of (trade, brain_call) tuples
  4. ThreadPoolExecutor(max_workers=4):
       - Submit get_snapshot(ticker, db) for each equity/option position in parallel
       - MF positions: no future, handled synchronously
  5. Collect futures one-by-one (serialized):
       a. equity/option: get snapshot result → call _compare_thesis(brain_call, trade, snapshot)
       b. mf: write result row immediately with note, no LLM call
       c. Write PositionAnalysisResult row
       d. Increment run.completed_positions, commit
  6. On any per-position exception: write error field, continue
  7. Set run.status='completed', run.finished_at=utcnow(), commit
  8. On unrecoverable job error: set status='error', error=str(e), commit
  9. Close session in finally block
```

**Why serialized writes:** SQLite default journal mode allows only one writer at a time. LLM calls are parallelized (the slow part), DB writes are serialized (fast). On PostgreSQL the serialization is unnecessary but harmless.

---

## LLM Comparison — `position_analyser.py`

### `_compare_thesis(brain_call, trade, snapshot) -> dict`

Single Gemini call using `RateLimitedLLM(get_llm(), flash_bucket)` — same pattern as `ripple_expander.py`.

**System prompt:** Senior cross-asset analyst for Indian markets (same persona as existing brain prompts).

**User message contains:**

*Entry context (from BrainCall):*
- ticker, direction, entry_price
- conviction at entry
- original reasoning
- ripple chain summary (first 500 chars of `ripple_chain_json`)

*Current position state (from PaperTrade):*
- current_price, unrealized_pnl_inr, unrealized_pnl_pct
- days_open, time_horizon_days, days remaining

*Fresh analysis (from PerAssetSnapshot):*
- technical_score, trend, RSI, MACD signal
- fundamental_score
- current recommendation + final_score from decision agent

**Required JSON response:**
```json
{
  "action": "HOLD",
  "updated_conviction": 0.74,
  "reasoning": "...",
  "changes": ["...", "..."]
}
```

`action` must be one of `HOLD`, `EXIT`, `REVERSE`. `updated_conviction` must be `0.0–1.0`. `changes` is a list of 2–5 bullet strings covering technical, news, and fundamental deltas.

**Parse strategy:** Same as `ripple_expander.py` — strip markdown fences with regex, `json.loads()`, validate required fields. On failure: raise exception → caller writes `error` field on result row, job continues.

### Asset class routing (in `positions_routes.py` background thread)

| `asset_class` | ticker passed to `get_snapshot()` |
|---|---|
| `equity` | `trade.ticker` |
| `option` | `trade.option_underlying` |
| `mf` | skipped — write note row immediately |

---

## `src/main.py` change

```python
from src.api.positions_routes import router as positions_router
# ...
app.include_router(positions_router)
```

---

## Error Handling

| Scenario | Behaviour |
|---|---|
| No open positions | `POST` returns `200 {"detail": "no open positions"}` — no run created |
| `get_snapshot()` fails for a position | Write `error` field on result row, continue with remaining positions |
| Gemini parse failure | Write `error` field on result row, continue |
| Entire job thread crashes | Set `run.status='error'`, `run.error=str(e)` |
| `job_id` not found | `GET` returns `404` |
| `BrainCall` missing for a trade | Skip position, write error row (`"BrainCall not found"`) |

---

## Testing

- **Unit — `position_analyser.py`:** monkeypatch `get_llm()` to return a mock that emits valid JSON; assert parsed verdict shape. Test invalid JSON path → exception raised.
- **Unit — `positions_routes.py`:** use in-memory SQLite + `TestClient`; mock `_run_analysis_job` to run synchronously; assert `POST` returns `job_id`; assert `GET` returns results.
- **Unit — asset class routing:** assert MF positions produce a note row without calling `get_snapshot()`; assert option positions pass `option_underlying` to `get_snapshot()`.
- **Integration guard:** existing SMTP block fixture in `conftest.py` (`tests/unit/`) ensures no real emails fire if analysis job happens to touch notifier code.
