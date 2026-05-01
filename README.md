# Stock-Analyser

**Stock Research AI** — a FastAPI-based multi-agent platform delivering institutional-grade equity research (BUY/HOLD/SELL) for Indian NSE/BSE stocks and commodities, powered by LangGraph and Google Gemini.

The platform operates in two complementary modes:
- **Request-driven** — a client calls `/analyze` with a ticker and gets back a scored research report in seconds
- **Autonomous** — a background brain pipeline continuously watches financial news, expands cross-asset ripple effects, and emits trading calls without any human trigger

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                        API Layer                        │
│          FastAPI routers  ·  src/main.py                │
└────────────────────────┬────────────────────────────────┘
                         │ /analyze
           ┌─────────────▼─────────────┐
           │      Agent Pipeline       │   LangGraph StateGraph
           │   src/agents/orchestrator │   7 sequential nodes
           └──┬──────┬──────┬──────┬───┘
              │      │      │      │
         Fund Tech  Trend  News  Decision → Research
              │      │      │      │
     ┌────────▼──────▼──────▼──────▼────────┐
     │         External Data Services        │
     │  yfinance · FMP · Finnhub · NewsAPI  │
     └────────────────┬──────────────────────┘
                      │
     ┌────────────────▼──────────────────────┐
     │  Analysis Engine  ·  Data Layer (SQLite/PG + ChromaDB) │
     └───────────────────────────────────────┘

┌────────────────────────────────────────────────────────┐
│               Live Brain Pipeline (autonomous)         │
│  News → Ripple Expand → Validate → Classify → Emit    │
│              src/brain/orchestrator.py                 │
└───────────────────────┬────────────────────────────────┘
                        │
     ┌──────────────────▼──────────────────┐
     │   Scheduler (APScheduler, 12 jobs)  │
     │       src/scheduler/scheduler.py    │
     └──────────────────┬──────────────────┘
                        │
     ┌──────────────────▼──────────────────┐
     │   Notifier & Ledger                 │
     │   Email alerts · Excel ledger · P&L │
     └─────────────────────────────────────┘
```

---

## Layers

### 1. API Layer — `src/api/` · `src/main.py`

`src/main.py` is the entry point. On startup it:
1. Calls `init_db()` to run SQLAlchemy migrations
2. Starts the APScheduler background scheduler
3. Mounts three routers: stock analysis, analysis management, and scheduler control

Key routes:
- `POST /stock/analyze` — runs the full agent pipeline for a ticker, returns a `StockReport`
- `GET /stock/scan` — bulk-scans a universe and ranks by opportunity score (`MarketScanner`)
- `GET /analysis/...` — retrieves stored analysis history and scan results

### 2. Agent Pipeline — `src/agents/`

The core of the request-driven path. `src/agents/orchestrator.py` builds a **LangGraph `StateGraph`** with seven sequential nodes and runs it for every `/analyze` call:

```
resolve_ticker → fundamental → technical → trend → news → decision → research
```

Each node is a plain Python function that reads from and writes to a shared `TypedDict` state:

| Agent | File | What it does |
|---|---|---|
| Fundamental | `fundamental_agent.py` | Fetches P/E, ROE, margins, debt — scores 0–10 by rule, then writes LLM narrative |
| Technical | `technical_agent.py` | Pulls OHLCV data, computes RSI/MACD/Bollinger/ATR, scores thresholds, writes LLM summary |
| Trend | `trend_agent.py` | Computes 5-yr CAGR, annualised volatility, max drawdown, SMA-50/200 crossover |
| News | `news_agent.py` | Fetches news from four-tier waterfall, applies keyword baseline then LLM sentiment |
| Decision | `decision_agent.py` | Combines all four scores with configurable weights → BUY/HOLD/SELL + entry/stop/target |
| Research | `research_agent.py` | Runs only for BUY/SELL — synthesises an LLM research brief from Moneycontrol + price history |

The design principle: **deterministic rule-based scoring prevents hallucinated numbers; the LLM adds readable justification.**

The final state is converted to a validated Pydantic `StockReport` in `_build_report()`.

### 3. Live Brain Pipeline — `src/brain/`

The autonomous counterpart to the agent pipeline. `src/brain/orchestrator.py` runs a 9-step sequence for each incoming news article:

```
deduplicate → ripple_expand → validate_universe → per_asset_snapshot
  → conflict_classify → reverse_trigger → cooldown_check → emit_call → tag_sector
```

Key modules:

| File | Role |
|---|---|
| `news_ingestion.py` | Polls RSS feeds, GDELT, and NSE filings every 5 minutes |
| `ripple_expander.py` | Asks Gemini Flash to generate a 3-tier cross-asset ripple graph; enforces hard caps (3/2/1) and conviction pruning in code |
| `universe.py` | Validates each ripple node against the NIFTY 500 + MCX callable universe (JSON config files in `universe_data/`) |
| `conflict_classifier.py` | Maps each ripple node against the technical snapshot → `Confirmed` / `News-only` / `Conflicted` |
| `memory.py` | `ActiveThesis` lifecycle — 24-hour cooldown prevents duplicate signals for the same asset/direction |
| `call_emitter.py` | Writes idempotent `BrainCall` rows to the database |

### 4. Analysis Engine — `src/analysis/`

Pure-computation modules with no I/O or LLM calls:

- `technical_indicators.py` — RSI, MACD, SMA-50/200, Bollinger Bands, ATR, volume trend, support/resistance. Uses `pandas-ta` with a manual NumPy EWM/rolling fallback so the module works even without C extensions.
- `trend_analysis.py` — 5-year CAGR, annualised volatility, max drawdown, SMA crossover trend direction.

### 5. External Data Services — `src/services/`

Thin adapters that return normalised structures and never raise — failures return empty defaults so a single source outage doesn't abort the pipeline:

| Service | Primary | Fallback |
|---|---|---|
| Market data (OHLCV) | yfinance | Alpha Vantage |
| Fundamentals | yfinance | Financial Modeling Prep (FMP) |
| News | Finnhub → NewsAPI → Moneycontrol | yfinance headlines |

`src/ai/llm_provider.py` wraps Google Gemini (via LangChain) as the single LLM provider used by all agents and the brain.

### 6. Data Layer — `src/data/`

`database.py` (the most-imported file in the codebase — fan-in 18) defines all SQLAlchemy ORM models:

| Model | Purpose |
|---|---|
| `StockAnalysis` | Stores every agent-pipeline result |
| `ScanResult` | Stores MarketScanner bulk runs |
| `BrainCall` | Central trade record from the brain pipeline |
| `PaperTrade` | Open/closed paper positions |
| `ActiveThesis` | Live Brain cooldown tracker |
| `EmailLog` | Deduplication guard for email delivery |

`schemas.py` defines the Pydantic v2 response models (`TechnicalAnalysis`, `FundamentalAnalysis`, `NewsSentiment`, `Recommendation`, `StockReport`) that flow between agents and out through the API.

`vector_store.py` wraps ChromaDB for semantic news search.

### 7. Scheduler & Jobs — `src/scheduler/`

`scheduler.py` is the APScheduler factory that registers 12 cron/interval jobs in the `Asia/Kolkata` timezone:

| Job | Cadence | What it does |
|---|---|---|
| `news_poll_job` | Every 5 min | Polls news sources and runs the brain pipeline |
| `proactive_scan_job` | Market hours | Bulk-scans the stock universe |
| `instant_emit_job` | Triggered | Opens PaperTrade rows for new BrainCalls |
| `mark_to_market_job` | Hourly | Evaluates exit triggers, updates P&L |
| `option_translation_job` | Every 5 min | Translates equity calls to NIFTY/BankNIFTY options |
| `mf_scan_job` | Friday 16:00 IST | Runs the Sharpe-ratio mutual fund scanner |
| `daily_digest_job` | 17:30 IST | Sends end-of-day digest email |

### 8. Notifier & Ledger — `src/notifier/`

Closes the loop from call emission to human notification:

- `jobs.py` — `instant_emit_job` opens `PaperTrade` rows with allocation gating and sends high-conviction HTML email alerts; `mark_to_market_job` evaluates target/stop/time exits; `daily_digest_job` aggregates all calls, P&L, and portfolio equity into the EOD email
- `email_templates.py` — renders inline-styled HTML for instant call alerts and the full digest
- `ledger_writer.py` — generates a 6-sheet openpyxl workbook atomically via temp-file rename
- `src/ledger/allocation_guard.py` — gates position sizing before any PaperTrade is opened

### 9. Options & Mutual Funds — `src/options/` · `src/mf/`

Two specialised verticals:

- **Options** — `translation_job.py` maps equity BrainCalls to NIFTY/BankNIFTY index option strikes; `commodity_job.py` handles MCX commodity option straddles; `chain_fetcher.py` and `strike_picker.py` query the Upstox broker API (`src/broker/`)
- **Mutual Funds** — `mf/scanner.py` runs every Friday and selects top-sector funds from the curated AMFI universe (`mf/universe_data/mf_universe.json`) using a Sharpe-ratio ranking

---

## Data Flow

### Request-driven (API call)

```
Client → POST /stock/analyze?ticker=RELIANCE
  → stock_routes.py
  → agents/orchestrator.py  (build + invoke LangGraph StateGraph)
    → fundamental_agent  (yfinance fundamentals → score + narrative)
    → technical_agent    (yfinance OHLCV → indicators → score + narrative)
    → trend_agent        (CAGR, drawdown, SMA crossover)
    → news_agent         (Finnhub/NewsAPI/Moneycontrol → sentiment)
    → decision_agent     (weighted score → BUY/HOLD/SELL + entry/stop/target)
    → research_agent     (BUY/SELL only → LLM research brief)
  → StockReport (Pydantic) → stored in DB → returned as JSON
```

### Autonomous (brain pipeline)

```
APScheduler (every 5 min)
  → news_poll_job
  → brain/news_ingestion.py  (RSS + GDELT + NSE filings)
  → brain/orchestrator.py
    → deduplicate (skip seen articles)
    → ripple_expander.py  (Gemini Flash → 3-tier cross-asset graph)
    → universe.py         (filter to NIFTY 500 + MCX callables)
    → per_asset_validator (fetch technical snapshot per ripple node)
    → conflict_classifier (Confirmed / News-only / Conflicted)
    → reverse_trigger     (check for thesis reversal)
    → memory.py           (24-hr cooldown check)
    → call_emitter.py     (write BrainCall to DB)
  → instant_emit_job      (open PaperTrade + send email alert)
  → 17:30 IST daily_digest_job (EOD email + Excel ledger)
```

---

## Setup

### Prerequisites

- Python 3.10+
- A Google Gemini API key (set as `GEMINI_API_KEY` in environment or `.env`)
- Optional: Finnhub, NewsAPI, FMP, Alpha Vantage API keys for richer data

### Install

```bash
pip install -r requirements.txt
```

### Run

```bash
uvicorn src.main:app --reload
```

The server starts at `http://localhost:8000`. On startup the database is initialised and the scheduler begins.

### API docs

FastAPI auto-generates interactive docs at `http://localhost:8000/docs`.

---

## Key Files at a Glance

| File | Role |
|---|---|
| `src/main.py` | App entry point — routers, startup hooks |
| `src/agents/orchestrator.py` | LangGraph pipeline builder and runner |
| `src/brain/orchestrator.py` | Brain pipeline coordinator |
| `src/brain/ripple_expander.py` | LLM-powered cross-asset ripple graph |
| `src/data/database.py` | All ORM models + session lifecycle |
| `src/data/schemas.py` | Pydantic v2 request/response models |
| `src/analysis/technical_indicators.py` | RSI, MACD, Bollinger, ATR computation |
| `src/scheduler/scheduler.py` | 12-job APScheduler registry |
| `src/notifier/jobs.py` | Paper-trade lifecycle + email delivery |
| `src/ledger/allocation_guard.py` | Position sizing gate |

---

## Brain Pipeline — Per-Instrument Position Analysis

### How the brain analyses each financial instrument

The brain is a **news-driven signal engine**. It does not poll positions on a schedule — it fires whenever a news article is ingested and maps out which instruments are affected and how.

#### Pipeline flow (per article)

```
News Sources (RSS / GDELT / NSE filings)
         │
         ▼
  [1] Dedup gate          — skip if article already processed
         │
         ▼
  [2] Ripple Expander     — 1 LLM call → 3-tier ripple graph
         │
         ▼
  [3] Universe Validator  — filter to callable instruments
         │
         ▼
  [4] Per-Asset Validator — run full analysis per instrument (4h cache)
         │
         ▼
  [5] Conflict Classifier — Confirmed / News-only / Conflicted
         │
         ▼
  [6] Reverse Trigger     — does this contradict an open thesis? (1 LLM call)
         │
         ▼
  [7] Memory / Cooldown   — skip if same asset+direction emitted in last 24h
         │
         ▼
  [8] Call Emitter        — idempotent insert → brain_calls table
```

#### [2] Ripple Expander (`src/brain/ripple_expander.py`)

One LLM call maps an article to a **3-tier cross-asset ripple graph**:

| Tier | What it represents | Cap |
|---|---|---|
| T1 | Primary assets directly hit (sector leaders, commodities, FX) | max 3 |
| T2 | Secondary assets affected by each T1 move | max 2 per T1 parent (6 total) |
| T3 | Tertiary ripple from each T2 | max 1 per T2 parent (6 total) |

Each node carries: `asset_hint` (ticker or MCX symbol), `direction` (BUY/SELL), `conviction` (0–1), `reasoning`. Conviction pruning happens in code — any node below 0.5 is dropped. Time horizons by tier: T1 → 5 days, T2 → 7 days, T3 → 10 days.

#### [3] Universe Validator (`src/brain/universe.py`)

Three-pass filter — a node only survives if it is:

1. In the **NIFTY 500** static list or the **MCX commodities** list
2. Ticker-shaped (`*.NS` / `*.BO` / `MCX_*`) and passes a yfinance 30-day volume gate (≥ ₹1 Cr average daily turnover) — cached 30 days
3. *(Natural-language hints like "PNG distributors" are dropped — logged to `ValidationFailure`)*

#### [4] Per-Asset Validator (`src/brain/per_asset_validator.py`)

For each surviving ticker, calls `run_analysis(ticker)` — the full LangGraph agents pipeline — then caches the result for **4 hours**. What the snapshot captures per instrument:

| Domain | Fields |
|---|---|
| Fundamental | `fundamental_score` (0–10), PE ratio, revenue growth, net profit growth, ROE, debt/equity, FCF, operating margin |
| Technical | `technical_score`, trend (Bullish/Bearish/Sideways), RSI, MACD signal, SMA-50/200, Bollinger Bands, ATR, volume trend, support/resistance, `current_price` |
| Trend | 5y CAGR, historical volatility, max drawdown, trend direction/strength |
| News | Sentiment score, headlines, catalysts |
| Decision | BUY/HOLD/SELL verdict, `final_score`, `entry_price`, `stop_loss`, `target_price` |

Entry/stop/target are passed through from the decision agent — the brain does not recompute price levels.

#### [5] Conflict Classifier (`src/brain/conflict_classifier.py`)

Pure rule-based, zero LLM cost:

| Technicals | News direction | Bucket |
|---|---|---|
| BUY | BUY | `Confirmed` |
| SELL | SELL | `Confirmed` |
| NEUTRAL (HOLD or score 4–6) | anything | `News-only` |
| BUY | SELL (or vice versa) | `Conflicted` |

#### [6] Reverse Trigger (`src/brain/reverse_trigger.py`)

Only fires when the node is T1, `conviction ≥ 0.6`, and an open thesis in the opposite direction exists. One LLM call decides YES/NO. On YES: emits a `REVERSE` call and closes the original thesis.

#### [7] Memory / Cooldown (`src/brain/memory.py`)

If the same `(asset, direction)` thesis was opened in the last **24 hours**, the call is skipped to prevent duplicate signal spam.

#### [8] Emitted call fields

```
ticker, direction (BUY/SELL/REVERSE)
entry_price, entry_window ("next 2 hours"), stop_loss, target_price
time_horizon_days (5 / 7 / 10 by tier)
tier_depth, tier_conflict (Confirmed / News-only / Conflicted)
conviction, ripple_chain (human-readable causal chain)
source_news (title + URL)
per_asset_snapshot (all analysis above)
thesis_id, emit_market_state, data_freshness
```

---

### What we are NOT checking yet

| Gap | Detail |
|---|---|
| **Post-entry thesis re-validation** | No live monitoring of open positions. Once a `PaperTrade` is open the brain never asks "does the thesis still hold?". A design spec exists (`docs/superpowers/specs/2026-05-01-positions-analysis-endpoint-design.md`) for a `POST /positions/analyse` endpoint — not implemented yet. |
| **MF position re-analysis** | Explicitly excluded. No NAV comparison against thesis, no exit signal for mutual fund positions. |
| **Options greeks / IV** | `PerAssetSnapshot` has no delta, gamma, theta, vega, or implied volatility. For options the underlying's equity snapshot is used — time decay and IV crush are invisible to the brain. |
| **Natural-language ticker resolution** | Asset hints like "City Gas stocks" are logged as `ValidationFailure` and dropped. No fuzzy-match or LLM-based resolution (Phase 2 planned). |
| **Earnings calendar / event-risk** | No awareness of earnings release dates. A 5-day BUY thesis opened 3 days before an earnings print carries unmodelled risk. |
| **FII / DII flow data** | Not ingested. Large institutional flows are only captured if they generate a news article. |
| **Macro / sector rotation model** | No standing macro model (interest rates, inflation regime, USD/INR). The ripple expander is per-article only. |
| **Dynamic position sizing** | `allocation_guard.py` enforces hard caps (60% equity / 20% MF / 20% options) but does no Kelly criterion, volatility-adjusted, or correlation-adjusted sizing. |
| **Scheduled position health check** | The brain only runs on new articles. If no relevant news arrives for 3 days, open positions age silently — no automatic expiry or closure signal. |
| **Commodity-specific fundamentals** | For MCX commodities the equity-style fundamental pipeline (PE, ROE, etc.) is applied, which does not apply. No inventory-level, production-data, or futures-curve analysis. |

#### Capability status at a glance

| Capability | Status |
|---|---|
| News → cross-asset ripple expansion | Live |
| NIFTY 500 + MCX universe validation | Live |
| Per-instrument: technical (RSI, MACD, SMA, ATR, Bollinger) | Live |
| Per-instrument: fundamental (PE, ROE, FCF, margins) | Live |
| Per-instrument: trend (CAGR, volatility, drawdown) | Live |
| Per-instrument: news sentiment | Live |
| Conflict classification (Confirmed / News-only / Conflicted) | Live |
| Reverse trigger on open theses | Live |
| 24h cooldown / deduplication | Live |
| Positions re-analysis endpoint (`POST /positions/analyse`) | Spec only, not built |
| MF position re-analysis | Not supported |
| Options greeks / IV in snapshot | Not captured |
| Natural-language ticker resolution | Not built (Phase 2) |
| Earnings calendar awareness | Not built |
| FII / DII flow data | Not ingested |
| Macro / sector rotation model | Not built |
| Dynamic position sizing | Hard caps only |
| Commodity-specific fundamentals | Not built |
