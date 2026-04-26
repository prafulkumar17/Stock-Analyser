# Cross-Asset Reasoning Engine — Design Spec

**Status:** Approved (pending user review)
**Phase:** 1 of 4 (the "brain" — see Roadmap)
**Date:** 2026-04-26

---

## Context

The current Stock Research AI is reactive — a user types a ticker, the system runs a per-ticker pipeline (`src/agents/orchestrator.py`) and returns a BUY/HOLD/SELL recommendation. The user wants it to become *autonomous and lateral*:

- Run 24/7 against sectors and the broader market without human input.
- React to news in real time, not just when asked.
- Reason about **second-order effects** ("Strait of Hormuz blocked → crude up → PNG distributors up → oil-importer airlines down") rather than only the obvious primary asset.
- Produce traceable BUY/SELL calls with entry, stop, target, time horizon, and reasoning.
- Track its own decisions in a paper-trade ledger so the user can grade it over time.

The user's stated stakes are high (real money will follow paper-trade validation), so the system must be **auditable, debuggable, and bounded in cost** — no opaque end-to-end agent loops, no LLM calls without rate-limit headroom, no hidden state.

This spec covers **Phase 1 — the cross-asset reasoning engine** (the "brain"). It writes calls to a database table; downstream phases consume from there:

- **Phase 2:** 24/7 scheduler + sector universes.
- **Phase 3:** Email notifier + Excel paper-trade ledger.
- **Phase 4:** Derivatives + mutual fund data sources (60/20/20 split realization).

Crypto is explicitly out of scope.

---

## Design decisions (locked-in)

| # | Decision | Choice |
|---|---|---|
| 1 | Callable universe | NIFTY 500 + MCX commodities (core) + LLM may *nominate* off-list NSE/BSE tickers; nominations pass a yfinance-validation + volume gate (avg daily ₹1Cr) before becoming callable |
| 2 | Reasoning depth | Always run all 3 hops; output as **3 separate tiers** (T1 Direct / T2 Lateral / T3 Speculative); each tier is a separate paper-trade bucket so user can grade them independently |
| 3 | Conflict resolution between news thesis and per-asset technicals | **3 buckets**: `Confirmed` (agree), `News-only` (technicals neutral), `Conflicted` (technicals disagree). Don't drop, don't blend — segregate so each behavior is independently learnable |
| 4 | News sources | GDELT 2.0 + RSS bundle (Economic Times, Mint, Business Standard, Moneycontrol) + NSE/BSE corporate filings. All free, no API keys |
| 5 | Memory model | Article dedupe + per-asset 24h cooldown + **explicit REVERSE trigger** when high-conviction tier-1 news contradicts a recent open thesis |
| 6 | Call output schema | Required fields (ticker, direction, entry, exit, reasoning, time horizon) **plus** auditability fields (`tier_depth`, `tier_conflict`, `conviction`, `ripple_chain`, `source_news`, `per_asset_snapshot`, `thesis_id`) |
| 7 | Architecture | Extend the existing LangGraph pattern — new `src/brain/orchestrator.py` runs *per news event* and reuses the existing per-ticker `src/agents/orchestrator.py` as a subroutine for validation |

---

## Architecture

### Module layout

```
src/brain/
├── orchestrator.py              # LangGraph: news event → calls (the new graph)
├── news_ingestion.py            # GDELT + RSS bundle + NSE/BSE filings
├── ripple_expander.py           # 1 LLM call per article → 3-tier ripple graph
├── universe.py                  # NIFTY 500 + MCX list + nominate-and-validate
├── universe_data/
│   ├── nifty500.json            # Static: NIFTY 500 tickers
│   └── mcx_commodities.json     # Static: MCX commodity list
├── conflict_classifier.py       # Pure rule: Confirmed / News-only / Conflicted
├── memory.py                    # Article dedupe + asset cooldown + open-thesis store
├── reverse_trigger.py           # Detect contradictory news → REVERSE call
├── call_emitter.py              # Pydantic-validated insert into brain_calls
├── rate_limiter.py              # Token-bucket pacer (12 RPM, exponential backoff on 429)
└── schemas.py                   # Pydantic: Article, RippleNode, RippleGraph, Call, Thesis
```

### LangGraph nodes

```
ingest_news_node
       │
       ▼
ripple_expand_node          ← 1 LLM call per article (returns 3 tiers, code-side branching cap)
       │
       ▼
validate_universe_node      ← 0-1 LLM call (only for natural-language hints)
       │
       ▼  (fan out per candidate asset)
per_asset_validate_node     ← invokes existing src.agents.orchestrator.run_analysis()
       │                       (skips that orchestrator's research_node)
       ▼
classify_conflict_node      ← pure rule, no LLM
       │
       ▼
memory_check_node           ← article dedupe + 24h cooldown
       │  (parallel)
       ▼
reverse_trigger_node        ← only fires for high-conviction T1 vs open opposite thesis
       │
       ▼
emit_calls_node             ← write to brain_calls table
```

### Data layer (new SQLAlchemy tables in `src/data/database.py`)

```python
processed_articles     # (article_id PK, source, fetched_at)
active_theses          # (thesis_id PK, asset, direction, opened_at, expires_at,
                       #  conviction, source_news_ids, status)
brain_calls            # full Call schema (see "Call schema" below)
brain_run_log          # (run_id, article_id, node_name, action, reason,
                       #  latency_ms, llm_tokens, timestamp)
llm_parse_failures     # (id, raw_response, prompt_hash, ts) — debugging surface
validation_failures    # (id, asset_hint, reason, ts) — hallucinated tickers
universe_nominations   # (ticker PK, validated_at, valid, avg_volume_inr, ts)
                       #   30-day cache for nominate-and-validate path
per_asset_snapshots    # (ticker PK, snapshot_json, as_of)
                       #   4-hour cache of run_analysis() output
```

**Indexes:**
- `brain_calls`: `UNIQUE(article_id, ticker, direction, hour_bucket)` — idempotency.
  `hour_bucket = floor(epoch_seconds / 3600)` — blocks duplicate emits within the same wall-clock hour.
- `active_theses`: index on `(asset, status)` for cooldown lookup.
- `processed_articles`: PK on `article_id` (hash of url + title).

### Reuse from existing code

| Existing | Reused as |
|---|---|
| `src/agents/orchestrator.py:run_analysis()` | Per-asset validator subroutine (skip its `research_node`) |
| `src/ai/llm_provider.py:get_llm()` | Same Gemini provider for all brain LLM calls |
| `src/data/database.py` SQLAlchemy session pattern | Extended with new tables; same session factory |
| `src/services/news_service.py` | Not reused — brain has its own ingestion (different sources, dedupe semantics) |

---

## Component contracts

### `news_ingestion`

**Signature:** `() → List[Article]`

- Pulls from: GDELT 2.0 (filtered to India / English / finance themes), RSS feeds (ET, Mint, Business Standard, Moneycontrol via `feedparser`), NSE/BSE corporate filings (HTTP JSON endpoints with User-Agent headers).
- Dedupes against `processed_articles` table (article_id = sha256(url + title)).
- Returns only unseen articles since last run.
- **No LLM calls.**

### `ripple_expander`

**Signature:** `Article → RippleGraph`

- **One LLM call per article.** Prompt instructs Gemini to return JSON with:
  - `event`: extracted event description
  - `tier_1`: up to 3 nodes — `{asset_hint, direction, conviction, reasoning}`
  - `tier_2`: up to 2 children per tier-1 node where `tier_1.conviction ≥ 0.5`
  - `tier_3`: up to 1 child per tier-2 node where `tier_2.conviction ≥ 0.5`
- Branching caps and conviction pruning **enforced in code, not prompt** — the LLM cannot drift past them.
- Output Pydantic-validated; parse failures retry once with strict-format reminder.
- `asset_hint` may be a ticker (`IGL.NS`) or a natural phrase (`"PNG distributors"`); `universe_validator` resolves.

### `universe_validator`

**Signature:** `List[asset_hint] → List[ticker]`

- **Direct match path:** static lookup against `nifty500.json` + `mcx_commodities.json`.
- **Natural-language path:** one cheap LLM call (Flash-Lite) to resolve phrases → ticker list (e.g., `"PNG distributors" → [IGL.NS, MGL.NS, GAIL.NS]`).
- **Nominate path:** off-list ticker → yfinance fetch → check (a) data exists, (b) avg 30-day volume × close > ₹1Cr, (c) regular trading. Result cached 30 days in `universe_nominations` table.
- Hallucinated tickers (e.g., `FAKE.NS`) silently dropped, logged to `validation_failures`.

### `per_asset_validator`

**Signature:** `ticker → per_asset_snapshot`

- Calls `src.agents.orchestrator.run_analysis(ticker)` as-is.
- **Skips** the existing orchestrator's `research_node` (we're already doing news-driven research; running it would duplicate Moneycontrol calls).
- Snapshot cached 4h per ticker — 70% expected hit rate across same-day news.
- ~4 LLM calls per ticker on cache miss; 0 on hit.

### `conflict_classifier`

**Signature:** `(ripple_node, snapshot) → Literal["Confirmed", "News-only", "Conflicted"]`

Pure rule, no LLM:

| News direction | Per-asset decision | Bucket |
|---|---|---|
| BUY | BUY (or score ≥ 6) | Confirmed |
| BUY | HOLD (score 4–6) | News-only |
| BUY | SELL (score ≤ 4) | Conflicted |
| SELL | SELL (or score ≤ 4) | Confirmed |
| SELL | HOLD | News-only |
| SELL | BUY | Conflicted |

### `memory_check`

**Signature:** `Call → Literal["emit", "skip"]`

- Skip if `(asset, direction)` has an open thesis within 24h.
- Pass otherwise.
- No LLM.

### `reverse_trigger`

**Signature:** runs in parallel to `memory_check`; checks open theses with *opposite* direction.

- Only fires for tier-1 nodes with `conviction ≥ 0.6` matching an asset with an opposite-direction open thesis.
- **One LLM call** per match: "Does this new article contradict the original thesis?" → if yes, atomic transaction:
  ```sql
  UPDATE active_theses SET status='reversed', closed_at=NOW(), closed_by_call_id=:X
    WHERE thesis_id=:original;
  INSERT INTO brain_calls (REVERSE call X);
  INSERT INTO active_theses (new opposite-direction thesis Y);
  ```
- Rare in practice (~0–2 per scan).

### `call_emitter`

**Signature:** `Call → call_id`

- Pydantic-validated insert into `brain_calls`.
- Phase 3 consumes from this table (poll or trigger; that's Phase 3's design choice). Phase 1's contract ends at the insert.

### Call schema (full)

```python
class Call(BaseModel):
    # Required (per user spec)
    ticker: str                          # "IGL.NS"
    direction: Literal["BUY", "SELL", "REVERSE"]
    entry_price: str                     # "475.00 - 480.00"
    entry_window: str                    # "next 2 hours"
    stop_loss: float
    target_price: float
    time_horizon_days: int
    reasoning: str

    # Auditability
    call_id: UUID
    timestamp: datetime
    tier_depth: Literal[1, 2, 3]
    tier_conflict: Literal["Confirmed", "News-only", "Conflicted"]
    conviction: float                    # 0.0–1.0
    ripple_chain: List[str]              # ["Iran attack (event)", "crude up (T1)", "PNG up (T2)"]
    source_news: List[NewsSource]        # title, url, source
    per_asset_snapshot: PerAssetSnapshot # fundamental_score, technical_score, trend, rsi, macd
    thesis_id: UUID                      # links related calls; reverse trigger uses this
    emit_market_state: Literal["open", "closed", "pre-open", "post-close"]
    data_freshness: Literal["fresh", "from_close", "stale"]
```

---

## Cost & rate-limit handling

**Free Gemini Flash limits:** 15 RPM, 1500 RPD, 1M TPM (per project / API key).

| Strategy | Where | Saves |
|---|---|---|
| Per-asset snapshot cache (4h TTL) | `per_asset_validator` | ~70% of validation calls |
| Universe nomination cache (30d TTL) | `universe_validator` | All but first-time nominations |
| Pure-rule classifier | `conflict_classifier` | All conflict-classification calls |
| Batch ripple expansion across articles | `ripple_expander` | 3–5× throughput when news flow is dense |
| Token-bucket pacer (12 RPM enforced) | `rate_limiter.py` | Stays inside 15 RPM with headroom |
| Flash-Lite for cheap calls (30 RPM) | `universe_validator`, `reverse_trigger` | Doubles RPM ceiling for non-critical paths |

**Realistic budget:** ~600–800 LLM calls/day for ~30 articles/day. Inside 1500 RPD with comfortable headroom. If volume scales 3×, add a second Gemini API key (separate free project), round-robin in `llm_provider.py` — no node changes.

**Walkthrough for one big news event** ("Iran strikes oil tankers in Strait of Hormuz"):

```
T+0s    GDELT poll returns article; not in processed_articles
T+1s    ripple_expander: 1 LLM call → 6 candidates across T1/T2/T3
T+2s    universe_validator: all 6 in NIFTY500/MCX → 0 LLM calls
T+3-15s per_asset_validator (parallel, 6 candidates):
        4 cache-hit, 2 cache-miss → 8 LLM calls
T+16s   conflict_classifier: pure rule → 0 LLM calls
T+17s   memory_check + reverse_trigger: no opposite open theses → 0 LLM calls
T+18s   emit_calls: 6 rows inserted into brain_calls
TOTAL:  9 LLM calls, ~18 seconds wall time
```

---

## Error handling & integrity

**Per-article atomicity** — wrap all writes for one article in a single DB transaction. Crash = ROLLBACK = retry next scan. No partial state.

**Idempotency** — `brain_calls` has `UNIQUE(article_id, ticker, direction, hour_bucket)`. Double-runs of the same article silently no-op.

**LLM output validation** — every response Pydantic-parsed. Parse failure: log to `llm_parse_failures`, retry with strict-format reminder. Second failure: mark article `processing_status='parse_failed'`, surfaced in daily ops summary.

**Hallucinated tickers** — universe validator catches them (static miss → yfinance empty → volume gate fail). Logged to `validation_failures`. Silently dropped.

**Stale data guards** — yfinance snapshot's `as_of` checked. >4h old AND market open → refetch. Market closed → mark call `data_freshness='from_close'`.

**Reverse-trigger atomicity** — three-table update wrapped in single transaction (see Reverse Trigger contract above). All-or-nothing.

**Audit trail** — every node writes to `brain_run_log`. The only debugging surface when a call goes wrong weeks later.

**Out of Phase 1:** Thesis expiry job (Phase 2 owns), multi-process concurrency control (Phase 2 if needed).

---

## Testing strategy

The `tests/` folder is empty today (just `__init__.py`). Set up pytest from scratch with five test layers:

### `tests/unit/` — one file per node
- `test_ripple_expander.py` — fake LLM returning canned JSON; verify Pydantic validation, branching cap (code-enforced), conviction pruning.
- `test_universe_validator.py` — static-list hits, natural-name LLM resolution, nominate-and-validate gate.
- `test_conflict_classifier.py` — table-driven over every `(news_direction × decision) → expected_bucket`. Pure determinism.
- `test_memory_check.py` — in-memory SQLite; verify cooldown + dedupe.
- `test_reverse_trigger.py` — fake LLM saying "yes" / "no"; verify 3-table atomic transaction.

### `tests/integration/`
- `test_brain_e2e.py` — synthetic article → full brain → assert expected `brain_calls` rows.
- `test_reverse_e2e.py` — open thesis → contradicting article → assert REVERSE + closed original in one commit.
- `test_idempotency.py` — same article run twice → exactly one set of calls (UNIQUE catches second).
- `test_atomicity.py` — inject fault mid-process → no partial state.

### `tests/llm_regression/`
~10 hand-curated golden articles in `fixtures/articles/`:
- Geopolitical (Hormuz-style)
- Earnings beat / miss
- RBI rate decision
- Company M&A
- Sector regulation
- Pure noise (assert: zero high-conviction calls)

Tolerance-based comparison — assert direction + tier + presence of expected tickers, not exact wording. Run weekly, alert on drift.

### `tests/property/`
Hypothesis-based invariants:
- Every emitted call's ticker ∈ validated universe.
- `tier_depth ∈ {1, 2, 3}`.
- REVERSE call → original thesis status = `'reversed'`.
- No two open theses for same `(asset, direction)`.

### `tests/cost/`
Run a representative day's articles with mock LLM, count calls. Fail if total > 1,200/day (200 headroom under 1,500 RPD). Catches prompt changes that explode token use.

### Stack
- `pytest`, `pytest-asyncio`
- `respx` (httpx mocking)
- In-memory SQLite for DB tests
- `hypothesis` for property tests
- `FakeLLM` test double in `tests/conftest.py` returning scripted responses keyed on prompt fingerprint

---

## Verification (end-to-end)

After implementation, verify Phase 1 is complete by running:

```bash
# 1. Unit tests pass
pytest tests/unit/ -v

# 2. Integration tests pass
pytest tests/integration/ -v

# 3. LLM regression suite passes (uses real Gemini)
pytest tests/llm_regression/ -v --use-real-llm

# 4. Cost regression stays under budget
pytest tests/cost/ -v

# 5. Property invariants hold
pytest tests/property/ -v

# 6. Manual smoke: feed one Hormuz-style article, inspect brain_calls table
python -m src.brain.orchestrator --article-fixture tests/llm_regression/fixtures/articles/hormuz.json
sqlite3 test.db "SELECT call_id, ticker, direction, tier_depth, tier_conflict FROM brain_calls ORDER BY timestamp DESC LIMIT 20;"
```

**Definition of done for Phase 1:**
- All five test layers green.
- Manual smoke produces a tier-1/2/3 set of calls for the Hormuz fixture (e.g., `MCX_CRUDE`, `IGL.NS`, `PETRONET.NS`).
- A hand-fed contradicting article causes a REVERSE call.
- A repeat of the same article produces zero new calls (idempotency).
- 24h cost regression test stays under 1,200 LLM calls.

Phase 2 (scheduler) and Phase 3 (email + Excel) build on top by reading `brain_calls` and `active_theses`. They do not modify Phase 1's logic.

---

## Out of scope (deferred to later phases)

- 24/7 scheduling and APScheduler wiring (Phase 2)
- Email notifier with rendered call card (Phase 3)
- Excel paper-trade ledger + daily P&L report (Phase 3)
- Derivatives / options data ingestion (Phase 4)
- Mutual fund (AMFI India) NAV ingestion (Phase 4)
- 60/20/20 portfolio allocation logic (Phase 4+)
- Crypto (explicitly excluded by user)
- Frontend rendering of brain calls
- Real-money execution
