# Mutual Fund Recommendations — Design Spec (Phase 4a)

**Status:** Approved (pending user review)
**Phase:** 4a of 4 (sub-phase of original Phase 4 — derivatives / 60-20-20 deferred to 4b / 4c)
**Date:** 2026-04-27
**Builds on:** Phase 1 (`...cross-asset-reasoning-design.md`) + Phase 2 (`...scheduler-and-sectors-design.md`) + Phase 3 (`...email-and-ledger-design.md`)

---

## Context

Phases 1–3 produced a 24/7 stock-and-commodities pipeline: news → brain → tagged calls → instant emails + daily digest + Excel ledger with per-cell P&L. The user's stated portfolio split is **60% options, 20% investments, 20% crypto** (crypto explicitly excluded). The "investments" bucket should include both stocks (already done) and **mutual funds** (this phase).

Phase 4a adds MF recommendations as a **separate proactive workflow**, not an extension of the news-driven brain. The reasoning: MFs are sector baskets that don't react to single-stock news the way individual tickers do. They're 90-day+ holds, not stop-and-target trades. Forcing them through `ripple_expander` would balloon prompts and risk LLM regressions on the existing equity flow.

After Phase 4a, the user gets a weekly Friday-evening MF pick per active sector, sized at ₹10K each, held for 90 days, MTM'd daily, and graded in a dedicated `MF Picks` sheet of the Excel ledger.

Phase 4b (derivatives/options) and Phase 4c (60-20-20 enforcement) are separate specs.

---

## Design decisions (locked-in)

| # | Decision | Choice |
|---|---|---|
| 1 | Brain integration model | **Separate proactive scanner job.** No extension of the news-driven `ripple_expander`. MFs flow through their own `mf_scan_job`. |
| 2 | Universe + ranking | **Hand-curated ~60-scheme starter list** (`mf_universe.json`). Direct-Growth plans only. Ranked by **Sharpe ratio** computed from trailing 365-day NAV history (`mfapi.in`). Risk-free rate hardcoded at 7% (Indian 10-yr G-Sec proxy). |
| 3 | Position lifecycle | **Fixed 90-day hold.** Daily MTM. **No stop loss, no target.** Close at NAV when 90 days elapse. REVERSE/cooldown not applicable for MFs. |
| 4 | Cadence + sizing | **Friday 16:00 IST scan** (30 min before Phase 3's daily digest, so picks land in the same Friday digest). **₹10K per pick** (same as stocks — clean apples-to-apples comparison). |
| 5 | Picks per scan | **Top 1 per active sector** (by Sharpe). Default active sectors `["IT", "Energy", "Commodities"]` → 3 picks/Friday. ~39 simultaneous MF positions after 13 weeks → ₹3.9L deployed. |

---

## Architecture

### Module layout

```
src/mf/
├── __init__.py
├── nav_fetcher.py         # mfapi.in HTTP client + per-day in-memory cache
├── universe.py            # MF universe loader + sector filter
├── universe_data/
│   └── mf_universe.json   # ~60 starter MF schemes (curated)
├── scanner.py             # Sharpe computation + top-1-per-sector picker
└── job.py                 # mf_scan_job (Friday 16:00 IST)
```

### Schema additions (`src/data/database.py`)

Both `BrainCall` and `PaperTrade` get the same set of new columns:

```python
asset_class             = Column(String, default='equity', index=True)
                          # 'equity' | 'mf' | 'commodity' | 'option' (option in 4b)
mf_scheme_code          = Column(String, nullable=True)        # AMFI scheme code, e.g. '120323'
mf_scheme_name          = Column(String, nullable=True)        # 'HDFC Top 100 Fund - Direct Growth'
mf_category             = Column(String, nullable=True)        # 'large_cap' | 'sector_it' | etc.
sharpe_at_pick          = Column(Float,  nullable=True)        # Sharpe ratio at the moment of pick
nav_history_window_days = Column(Integer, nullable=True)       # typically 365
```

For stocks/commodities, all the `mf_*` and `sharpe_at_pick` columns are NULL. For MFs, the `ticker` column reuses to hold the `mf_scheme_code` for compactness (we don't add a parallel `ticker_or_scheme` column).

### One new scheduler job

| Job | Cadence (IST) | Purpose |
|---|---|---|
| `mf_scan_job` | **Fri 16:00** (30 min before `daily_digest_job`) | For each active sector, rank funds tagged with that sector by Sharpe ratio, pick top-1, emit `BrainCall` + open `PaperTrade` (90-day expiry, no stop/target). Skip if same scheme already has an open `paper_trade`. |

Registered in Phase 2's `src/scheduler/scheduler.py:start()` alongside the existing 7 → **8 jobs total**.

### Data flow

```
mf_scan_job (Fri 16:00 IST)
  ↓
1. read active sectors via get_active_sectors(db)
2. for each sector:
     a. filter mf_universe to funds tagged with this sector
     b. for each candidate fund:
          - skip if open paper_trade already exists for this scheme
          - fetch 365 days NAV via mfapi.in (cached per-day)
          - compute Sharpe ratio (annualised)
     c. pick top-1 by Sharpe (skip sector if no eligible fund)
     d. emit BrainCall (asset_class='mf', synthetic article_id='mfscan-<sector>-<unix_ts>',
                        ticker=scheme_code, direction='BUY', tier_depth=1,
                        tier_conflict='Confirmed', conviction=0.7,
                        time_horizon_days=90, stop_loss=None, target_price=None,
                        sector=<active_sector>, generated_by='mf_scan',
                        mf_scheme_code, mf_scheme_name, mf_category, sharpe_at_pick)
     e. open PaperTrade via PaperTradeLedger.open_trade(call, current_price=current_nav)
        — works as-is because stop/target are already Optional
  ↓
3. record SchedulerJobRun row with summary like
   "IT: Tata Digital India (Sharpe 1.85); Energy: DSP Natural Resources (Sharpe 1.42); Commodities: skipped (no eligible funds)"
```

### Reuse from previous phases

| From | Reused as |
|---|---|
| Phase 2 `src/scheduler/sectors.py:get_active_sectors(db)` | Tells us which sectors to scan |
| Phase 3 `PaperTradeLedger.open_trade()` | Opens MF positions exactly like stocks (notional/entry → qty); stop/target Optional already |
| Phase 2 `scheduler.start()` | Extended with the 1 new job |
| Phase 3 `mark_to_market_job` | Iterates ALL open positions; **one small extension**: dispatch to NAV fetcher for `asset_class='mf'`, yfinance for others |
| Phase 3 `daily_digest_job` | Existing digest renders MFs alongside stocks (closed MF trades show in "Closed today" automatically) |
| Phase 3 `ledger_writer.py` | 4 sheets get an `asset_class` column; new 5th sheet "MF Picks" added |

### Phase 1+2+3 code is untouched **except**:
- 6 new columns on `BrainCall` and `PaperTrade` (Phase 1+3 schemas)
- 1 new job registered in `scheduler.start()` (Phase 2)
- 1 new branch in `mark_to_market_job` (Phase 3)
- New section in digest template + new column on closed-trades table (Phase 3)
- New "MF Picks" sheet in `ledger_writer` + `asset_class` column on existing sheets (Phase 3)

---

## MF universe + Sharpe scoring

### `mf_universe.json` shape

```json
{
  "schemes": [
    {
      "scheme_code": "120323",
      "scheme_name": "HDFC Top 100 Fund - Direct Growth",
      "amc": "HDFC",
      "category": "large_cap",
      "sector": "Other"
    },
    {
      "scheme_code": "118780",
      "scheme_name": "Tata Digital India Fund - Direct Growth",
      "amc": "Tata",
      "category": "sector_it",
      "sector": "IT"
    }
    /* ... ~60 entries total ... */
  ]
}
```

**Coverage targets** (~60 entries):
- Large cap: 5 · Mid cap: 5 · Small cap: 5 · Flexi/multi cap: 5 · Index: 5 · Hybrid: 3 · Sector funds (IT, Banking, Energy, Pharma, Auto, FMCG, Consumer Durables, etc.): ~25–30

All schemes are **Direct plan, Growth option** (lower expense ratio, no dividend complications for paper-trade P&L).

### Sector mapping rules

- **Sector-specific funds** (Tata Digital India, ICICI Pharma) → tagged with the matching Phase 2 sector (`IT`, `Pharma`, etc.)
- **Broad-market funds** (large/mid/small/flexi/index/hybrid) → tagged `Other`. To get broad-market picks, the user adds `"Other"` to active sectors via `PUT /scheduler/active-sectors`.

With default active sectors `["IT", "Energy", "Commodities"]`, the scanner emits 3 sector-specific MF picks per Friday (assuming each sector has at least one eligible fund).

### Sharpe ratio computation

For each candidate:

1. Fetch 365 days of NAV via `https://api.mfapi.in/mf/{scheme_code}` (community AMFI mirror, free, no key).
2. Compute daily returns: `nav[t] / nav[t-1] - 1`.
3. Annualise:
   - `annualised_return = mean(daily_returns) × 252`
   - `annualised_volatility = std(daily_returns) × sqrt(252)`
4. **Sharpe** = `(annualised_return − 0.07) / annualised_volatility` (7% risk-free hardcoded).

### Tie-breaks

1. Higher annualised return wins.
2. If still tied: longer NAV history wins (proxy for "established fund").

### Edge cases

- **Fund has < 365 days NAV** → skipped (Sharpe unreliable on short windows).
- **`mfapi.in` returns 404 / empty** → log to `validation_failures`, skip.
- **`mfapi.in` 5xx / network error** → retry once with 2s backoff, then skip.
- **Negative Sharpe** → still eligible; ranks last. Scanner emits the *least-bad* fund per sector.
- **No eligible funds for an active sector** (e.g., "Aviation" — no Aviation MFs exist) → emit zero picks for that sector that week. Recorded in `SchedulerJobRun.summary`.
- **All `mfapi.in` calls fail** (service down) → 0 picks emitted. Job records `status='partial'` + summary `"all sectors failed"`. Digest still renders, with "(mfapi.in unavailable, no picks today)" in the MF Picks section.
- **Same fund re-eligible while open position exists** → skipped. Same fund only entered once until its 90-day position closes. Replaces the Phase 1 24h cooldown logic for MFs.

---

## Email digest + Excel ledger integration

### Daily digest changes (`render_daily_digest_email`)

Three additions, all gated by `asset_class`:

**1. New section: "MF Picks This Week"** — only renders if today is Friday AND there are MF picks today. Lists scheme_name, NAV at pick, Sharpe at pick, sector, category.

**2. Existing 3×3 cell grid** stays equity-only (`asset_class='equity'` filter). MFs are always (T1, Confirmed) so including them would distort the grid.

**3. Existing "Closed today" table** gets an `asset` column. MF closes (90 days post-pick) appear here mixed with closed stocks.

### Excel ledger changes (`ledger_writer.py`)

| Sheet | Change |
|---|---|
| `Open Positions` | Add `asset_class` column. MF rows show `mf_scheme_code` in the existing `ticker` column. |
| `Closed Positions` | Add `asset_class` column. |
| `Per-Cell Summary` | **Filter to `asset_class='equity'`** — keeps the equity-only 3×3 grid clean. MFs are always one cell so including them is meaningless. |
| `Daily Equity Curve` | Unchanged structure; numbers naturally include MF P&L. |
| **NEW: `MF Picks`** | Per-MF-trade view: trade_id, scheme_code, scheme_name, amc, category, sector, picked_at, sharpe_at_pick, entry_nav, current_nav, units, status, days_held, pnl_pct, pnl_inr, exit_nav. Aggregates at the bottom: total positions, mean Sharpe, mean realized P&L, % winners. |

### `mark_to_market_job` extension

```python
# In mark_to_market_job's per-trade loop, replace the price fetch with:
if trade.asset_class == 'mf':
    price = mf_nav_fetcher.get_nav(trade.mf_scheme_code)
else:
    price = price_fetcher.get_close_price(trade.ticker)
```

Both fetchers are typed `(str) -> Optional[float]`. Existing `evaluate_exit` logic falls through to the time-expired branch for MFs since their `stop_loss` and `target_price` are `None`.

---

## Error handling & edge cases

### NAV fetch failures

| Failure | Response |
|---|---|
| Network timeout / 5xx | Retry once with 2s backoff. If still fails → `None`. Scanner skips this fund. |
| Scheme code not found (404) | Return `None`. Log to `validation_failures`. Surfaced in next admin review. |
| < 365 days history | Return `None`. Log + skip. |

### MF MTM failures

NAV is published once per day. If `mfapi.in` is down at 15:35 IST during `mark_to_market_job`:

- Position keeps yesterday's `current_price` and `unrealized_pnl_inr`. Acceptable — MFs only update once daily anyway.
- After **3 consecutive MTM failures**, mark `status='closed_data_lost'` (same fallback as Phase 3 for delisted stocks).

### Universe staleness

`mf_universe.json` is static. Schemes occasionally:
- **Renamed** (fund house rebrand) — cosmetic; `scheme_code` is stable.
- **Merged / wound up** — `scheme_code` stops resolving. 404-handler catches it; manual cleanup of the JSON when this happens (rare for established funds).

No automated AMFI sync in v1.

### Out-of-scope failure modes

- **Manager change / strategy drift** — Sharpe is computed mechanically from history; we don't detect.
- **Fund freezes** (Franklin Templeton 2020 case) — frozen funds stop NAV updates → eventually trip the 3-day MTM-failure fallback.
- **Stop-loss for catastrophic events** — none. v1 trusts the 90-day hold + Sharpe-based picking.

---

## Testing strategy

### `tests/unit/`

- **`test_phase4a_tables.py`** — 6 new columns on `BrainCall` and `PaperTrade` exist with correct defaults; existing rows (without the new columns set) still queryable.
- **`test_mf_nav_fetcher.py`** — `mfapi.in` mocked via `respx`. Cache hit/miss, 404 → None, network error → None, 365-day window respected.
- **`test_mf_universe.py`** — `mf_universe.json` parses; sector lookup; filter-by-active-sector returns expected funds.
- **`test_mf_scanner.py`** — Sharpe computation table-driven (synthetic NAV histories with known Sharpe), tie-break logic, "skip if open position exists" gate, "no funds for sector" handling.
- **`test_mf_scan_job.py`** — Job orchestration: emits BrainCall + PaperTrade per active sector, records `SchedulerJobRun`, handles all-funds-fail gracefully.
- **`test_email_templates_mf.py`** — Daily digest renders new "MF Picks This Week" section on Friday with picks; doesn't render on other days; "Closed today" table includes `asset_class` column.
- **`test_ledger_writer_mf.py`** — New `MF Picks` sheet exists with expected columns and aggregates; `asset_class` column on Open/Closed sheets; Per-Cell Summary still equity-only.

### `tests/integration/`

- **`test_phase4a_e2e.py`** — Friday-time-mocked end-to-end: seed active sectors → run mf_scan_job → verify 1 BrainCall + 1 PaperTrade per active sector, `asset_class='mf'`, `expires_at = picked_at + 90d`. Then run mark_to_market_job with mocked NAV → verify MF position MTMs correctly.
- **`test_phase4a_close_at_expiry.py`** — Time-warp test: open MF position with `expires_at` in the past → run mark_to_market_job → verify position closes with `exit_reason='closed_time'` and shows up in the digest.

### Out of scope for tests

- **Real `mfapi.in`** — `respx`-mocked; no third-party quota burn in CI.
- **Real Sharpe over real funds** — too regression-fragile (Sharpe drifts daily). Snapshot-tested with synthetic NAV series.
- **Email rendering across email clients** — same as Phase 3 (Gmail-tested manually after first deploy).
- **APScheduler cron firing** — trusted; we test job functions directly.

---

## Verification (end-to-end)

```bash
# 1. All test layers green
pytest tests/unit/ tests/integration/ -q

# 2. Boot API; scheduler starts with 8 jobs
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 8 jobs registered (Phase 3's 7 + mf_scan)

# 3. Trigger a Friday scan manually (time-warp not needed; just call it)
python -c "from src.mf.job import mf_scan_job; mf_scan_job()"
# Then inspect the picks
sqlite3 test.db "SELECT mf_scheme_code, mf_scheme_name, sector, sharpe_at_pick FROM brain_calls WHERE asset_class='mf' ORDER BY timestamp DESC LIMIT 10;"
sqlite3 test.db "SELECT trade_id, mf_scheme_name, status, opened_at FROM paper_trades WHERE asset_class='mf' ORDER BY opened_at DESC LIMIT 10;"

# 4. Trigger MTM
python -c "from src.notifier.jobs import mark_to_market_job; mark_to_market_job()"
# Open ledger.xlsx → 5 sheets now, including "MF Picks" with the new picks

# 5. Trigger digest
python -c "from src.notifier.jobs import daily_digest_job; daily_digest_job()"
# Inbox: digest email with new "MF Picks This Week" section
```

### Definition of done for Phase 4a

- All test layers green.
- `uvicorn src.main:app` boots; `/scheduler/status` shows **8 jobs**.
- Friday 16:00 IST: `mf_scan_job` emits ≤ N picks (one per active sector with eligible funds).
- Friday 16:30 IST digest email includes the "MF Picks This Week" section.
- `ledger.xlsx` has the new `MF Picks` sheet populated.
- After 90 days, an MF position closes via `mark_to_market_job` with `exit_reason='closed_time'` and shows in "Closed today" of the next digest.
- Re-running `mf_scan_job` on the same Friday produces no duplicate picks (skipped because open positions exist for the picked schemes).

---

## Out of scope (deferred to later phases / polish)

- **Phase 4b — Derivatives / options** — separate spec; the harder problem (strikes, expiries, lot sizes, Greeks).
- **Phase 4c — 60/20/20 allocation enforcement** — small follow-up after 4b lands.
- **Frontend** (after 4c) — will consume `paper_trades` filtered by `asset_class` for asset-class views.
- **Real-money execution** — forever out of scope.
- **AUM data ingestion** — would let us auto-rank "top 100 funds" without hand-curation. Defer until the curated list proves insufficient.
- **Manager-tenure / strategy-drift detection** — too sophisticated for v1.
- **Stop-loss for catastrophic MF events** — explicitly accepted as v1 risk.
- **Index-fund passive allocation strategy** — different paradigm; could be Phase 4d.
- **Debt MFs / liquid funds** — different return profile, different reasoning. Out for v1.
- **MF SIP simulation** (recurring monthly buys) — explicitly out; v1 is one-shot weekly picks.
- **Tax / exit-load modeling** — out of scope.
