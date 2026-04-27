# Index Options (NIFTY + BankNIFTY) — Design Spec (Phase 4b-i)

**Status:** Approved (pending user review)
**Phase:** 4b-i of 4 (sub-phase of original Phase 4 — stock options 4b-ii and 60/20/20 enforcement 4c are separate later specs)
**Date:** 2026-04-27
**Builds on:** Phases 1 + 2 + 3 + 4a

---

## Context

Phases 1–4a built a 24/7 stocks + commodities + mutual funds pipeline. The user's 60/20/20 split puts **60% in options** — by far the biggest target bucket. Phase 4b-i adds **NIFTY + BankNIFTY index options** as the first chunk: just 2 underlyings, well-defined lot sizes, the most-liquid options market in India, and NSE's free option chain API as the data source. Stock options (many underlyings, varying lot sizes, less liquid for non-NIFTY-50 names) are a follow-up Phase 4b-ii.

Two paths feed options:
1. **Translation rule** — high-conviction stock signals from the existing brain (`tier=1, Confirmed, conv≥0.75`) get auto-translated into corresponding NIFTY/BankNIFTY option positions. Reuses 4 phases of validated brain work, no prompt regression risk.
2. **Proactive monthly straddles** — first Monday of each month at 09:30 IST, open ATM CE + PE legs on NIFTY and BankNIFTY for the current monthly expiry. Direction-neutral, hedges the brain's directional bets, gives baseline market-volatility exposure.

After 4b-i, the user gets options surfaced in the daily digest + dedicated `Options` sheet in the Excel ledger, with per-leg P&L for grading. Phase 4c will later enforce the 60/20/20 capital split.

Stock options (4b-ii), Greeks-based exits, multi-leg strategies beyond straddles, real-money execution, and crypto remain out of scope.

---

## Design decisions (locked-in)

| # | Decision | Choice |
|---|---|---|
| 1 | Brain integration model | **Hybrid (D):** translation rule (high-conviction equity signals → corresponding index option) + separate proactive job (monthly straddles). |
| 2 | Proactive scanner strategy | **Monthly ATM straddles** on NIFTY + BankNIFTY (B). One CE + one PE at ATM, monthly expiry. Direction-neutral. |
| 3 | Position sizing | **1 lot per signal regardless of premium (A).** Capital deployed varies (₹2K–30K). Matches retail options behavior. Phase 4c will track *deployed capital* per asset class for 60/20/20 enforcement. |
| 4 | Exit logic | **Premium-based -50%/+100% + expiry-day-minus-1 forced close (A).** Per-leg evaluation (each straddle leg evaluated independently). |
| 5 | Strike / expiry / underlying mapping | **Horizon-aware (B):** ATM strike, expiry matches `time_horizon_days` (≤5d → weekly; 6–20d → bi-weekly; >20d → monthly), Banking → BankNIFTY, all other sectors → NIFTY, Commodities → skip. |

---

## Architecture

### Module layout

```
src/options/
├── __init__.py
├── chain_fetcher.py         # NSE option chain HTTP client + per-day cache
├── strike_picker.py         # ATM rounding + sector→underlying + horizon→expiry
├── translation_job.py       # high-conviction brain signals → option positions
├── proactive_job.py         # first-Monday-of-month ATM straddle scanner
└── ledger_helpers.py        # option-specific entry/exit/MTM helpers
```

### Two new scheduler jobs

These get registered in Phase 2's `src/scheduler/scheduler.py:start()` alongside the existing 8 → **10 jobs total**.

| Job | Cadence (IST) | Purpose |
|---|---|---|
| `option_translation_job` | every 5 min (alongside `instant_emit_job`) | For new BrainCalls since last run with `tier=1, conflict=Confirmed, conv≥0.75, asset_class='equity'`: translate to an index option per the rules in "Strike / expiry / underlying mapping" below. Cooldown: skip if open position already exists for `(underlying, strike, expiry, CE/PE)`. |
| `option_proactive_job` | **first Monday of each month, 09:30 IST** | Open an ATM straddle (CE + PE) on NIFTY and another on BankNIFTY for the current month's expiry (or next month's if <7 days to current expiry). Skip per-leg if already open for this expiry. |

### Schema additions on existing `BrainCall` and `PaperTrade`

```python
# Option-specific metadata (NULL for non-option asset classes)
option_underlying  = Column(String, nullable=True, index=True)  # 'NIFTY' | 'BANKNIFTY'
option_type        = Column(String, nullable=True)              # 'CE' | 'PE'
option_strike      = Column(Float, nullable=True)
option_expiry      = Column(Date, nullable=True, index=True)    # Thursday of expiry week
option_lot_size    = Column(Integer, nullable=True)             # 50 | 15
option_lots        = Column(Integer, nullable=True)             # always 1 in v1
straddle_id        = Column(String, nullable=True, index=True)  # links CE+PE legs of same straddle
```

`asset_class` from Phase 4a expands: `'equity' | 'mf' | 'commodity' | 'option'`. For options, `ticker` reuses to hold a synthetic option ID like `NIFTY-23000-CE-2026-05-08` for searchability.

### Sizing & P&L semantics

- **Sizing:** 1 lot per signal. `notional_inr = entry_premium × lot_size × 1` (varies ₹2K–30K).
- **Quantity:** `option_lot_size × option_lots` (= 50 for NIFTY, 15 for BankNIFTY).
- **P&L formula:** `(current_premium − entry_premium) × quantity` — same shape as stocks but the price is *premium*. Always BUY in v1 (we don't write/short options) — so the formula is BUY-only.

### Three exit triggers (per-leg)

1. **Target hit:** `current_premium ≥ entry_premium × 2.0` → close at target premium (= `entry × 2.0`, optimistic execution per Phase 3 convention).
2. **Stop hit:** `current_premium ≤ entry_premium × 0.5` → close at stop premium (= `entry × 0.5`).
3. **Expiry-day-minus-1:** force close on `expiry - 1 day` at last close premium (avoids settlement-day chaos).

Implemented as a small dispatch in the ledger: new `evaluate_exit_option(trade, current_premium)` method on `PaperTradeLedger` reusing the existing close-trade infrastructure.

### Reuse from previous phases

| From | Reused as |
|---|---|
| Phase 1 brain signals (`BrainCall` rows with `tier=1, Confirmed, conv≥0.75, asset_class='equity'`) | Source for `option_translation_job` |
| Phase 2 sector taxonomy (`sectors.json`) | Banking → BankNIFTY; all other sectors → NIFTY; Commodities → skip |
| Phase 3 `PaperTradeLedger` | Reused with new `open_option_trade()` and `evaluate_exit_option()` |
| Phase 3 `mark_to_market_job` | New branch for `asset_class='option'` calling `chain_fetcher.get_option_premium` |
| Phase 3 `EmailLog` + digest template | New "Options Today" section + extended closed-today table |
| Phase 4a `asset_class` column | Adds `'option'` value |
| Phase 4a Excel ledger | New 6th sheet `Options`; existing sheets show option rows via `asset_class` column |
| Phase 2 scheduler | 2 more jobs registered → 10 total |

Phases 1–4a code is **untouched** except: 7 new columns on `BrainCall` + `PaperTrade`, new branches in `mark_to_market_job` and digest template, 2 jobs registered in `scheduler.start()`, instant-email criteria refined to exclude `asset_class='option'`.

---

## NSE option chain mechanics

### API endpoints

```
GET https://www.nseindia.com/api/option-chain-indices?symbol=NIFTY
GET https://www.nseindia.com/api/option-chain-indices?symbol=BANKNIFTY
```

NSE requires browser-style headers (else 401):

```python
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (StockBrain/1.0)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/option-chain",
}
```

Response shape (abbreviated):
```json
{
  "records": {
    "underlyingValue": 23042.50,
    "expiryDates": ["2026-05-08", "2026-05-15", "2026-05-29", ...],
    "data": [
      {
        "strikePrice": 23000,
        "expiryDate": "2026-05-08",
        "CE": {"lastPrice": 145.30, "openInterest": 12500, ...},
        "PE": {"lastPrice": 102.50, "openInterest": 9800, ...}
      }
    ]
  }
}
```

### `chain_fetcher.py` API

- `get_chain(underlying: str) -> dict` — full chain for `NIFTY` or `BANKNIFTY`, cached per `(underlying, today)`.
- `get_option_premium(underlying, strike, expiry, option_type) -> Optional[float]` — last price for a specific contract.
- `get_underlying_spot(underlying) -> Optional[float]` — current `underlyingValue`.
- `get_available_expiries(underlying) -> list[date]` — sorted ascending.

All return `None`/`[]` on errors — never raise. Translation and proactive jobs gracefully skip.

### Strike picker

```python
NIFTY_STRIKE_INTERVAL = 50
BANKNIFTY_STRIKE_INTERVAL = 100

def pick_atm_strike(underlying: str, spot: float) -> float:
    interval = 50 if underlying == "NIFTY" else 100
    return round(spot / interval) * interval
```

### Sector → underlying mapping

```python
def underlying_for_sector(sector: str) -> Optional[str]:
    if sector == "Banking":
        return "BANKNIFTY"
    if sector == "Commodities":
        return None  # skip — no MCX index option in NSE
    return "NIFTY"
```

### Horizon → expiry mapping

```python
def pick_expiry(underlying: str, time_horizon_days: int, today: date) -> Optional[date]:
    available = get_available_expiries(underlying)  # sorted ascending
    target = today + timedelta(days=time_horizon_days)
    for exp in available:
        if exp >= target:
            return exp
    return available[-1] if available else None
```

NSE serves multiple expiries (typically 5–10 ahead). The picker uses the earliest expiry ≥ target, falling back to the latest if horizon exceeds NSE's longest. Since NSE's served expiry list already accounts for holidays, we don't maintain a holiday calendar manually.

---

## Translation rule — full algorithm

```
For each new BrainCall in (translation_job's last_run, now]:
  If call.asset_class != 'equity':                       skip
  If NOT (tier_depth == 1 AND tier_conflict == 'Confirmed'
          AND conviction >= 0.75):                       skip — not high-conviction

  underlying = underlying_for_sector(call.sector)
  If underlying is None:                                 skip — Commodity / unsupported sector

  spot   = chain_fetcher.get_underlying_spot(underlying)
  expiry = pick_expiry(underlying, call.time_horizon_days, today)
  strike = pick_atm_strike(underlying, spot)
  option_type = 'CE' if call.direction == 'BUY' else 'PE'
  premium = chain_fetcher.get_option_premium(underlying, strike, expiry, option_type)

  If premium is None or premium <= 0:                    skip — no quote / illiquid

  If has_open_option(underlying, strike, expiry, option_type, db):
    skip — cooldown.

  Emit a NEW BrainCall with asset_class='option' + all option_* fields populated,
    article_id='option-translate-<orig_call_id>',
    generated_by='option_translation',
    ticker = synthetic_id e.g. 'NIFTY-23000-CE-2026-05-08'.

  Open PaperTrade via PaperTradeLedger.open_option_trade(...).
```

### Cooldown semantics

Cooldown is *while position is open*, not 24h. Same pattern as MFs in Phase 4a:

```python
def has_open_option(underlying, strike, expiry, option_type, db) -> bool:
    return db.query(PaperTrade).filter_by(
        option_underlying=underlying, option_strike=strike,
        option_expiry=expiry, option_type=option_type,
        status='open',
    ).first() is not None
```

If 5 IT-sector BUYs hit the brain in the same hour, only the first opens a `NIFTY-23000-CE-<this-Thursday>` position; the next 4 hit cooldown and skip.

---

## Proactive monthly straddle algorithm

```
First Monday of each month at 09:30 IST:
  for underlying in ['NIFTY', 'BANKNIFTY']:
    expiry = monthly_expiry_for_this_or_next_month(underlying, today)
    spot   = chain_fetcher.get_underlying_spot(underlying)
    strike = pick_atm_strike(underlying, spot)
    straddle_id = uuid4().hex

    for opt_type in ['CE', 'PE']:
      premium = chain_fetcher.get_option_premium(underlying, strike, expiry, opt_type)
      If premium is None or premium <= 0:                continue — log
      If has_open_option(underlying, strike, expiry, opt_type, db):  continue
      Emit BrainCall with asset_class='option', generated_by='option_proactive', straddle_id
      Open PaperTrade with same straddle_id linking CE+PE legs.
```

### Monthly expiry rules

- "Monthly" = last Thursday of a month (Indian convention).
- If today is more than 7 days before this month's monthly expiry → use this month's monthly expiry.
- Else use next month's (avoid theta cliff in the last week).
- Holiday-shifted Thursdays are handled by NSE's served expiry list (we just iterate `get_available_expiries()` and pick the latest within-month).

Each straddle is **2 separate `PaperTrade` rows** sharing a `straddle_id`. The legs are evaluated independently for stop/target — one leg might hit target while the other hits stop. The Excel `Options` sheet groups by `straddle_id` for visualization.

---

## Email digest + Excel ledger integration

### Daily digest changes (`render_daily_digest_email`)

**1. New section: "Options Today"** — only renders if any option PaperTrade was opened today. Lists each leg with: contract identifier, expiry, premium, lot info, source (translation or proactive + straddle context).

**2. "At a glance" counts** add an option line:
```
Calls emitted today:  14 (8 BUY · 5 SELL · 1 REVERSE)
MF picks today:        0
Options opened today:  3 (2 translation · 1 straddle)
```

**3. "Closed today" table** — options mixed in via existing `asset` column from Phase 4a.

**4. Existing 3×3 cell grid** stays equity-only (already filtered in 4a — options inherit).

### Instant email criteria — important refinement

```python
def is_instant_criteria(call):
    return (call.asset_class == 'equity'
            and call.tier_depth == 1
            and call.tier_conflict == 'Confirmed'
            and call.conviction >= 0.75)
```

Translated option calls do NOT trigger their own instant emails — otherwise every high-conviction stock signal would generate two emails (one for the stock, one for the translated option). The user gets the stock email; the option appears in the daily digest.

### Excel ledger changes (`ledger_writer.py`)

**New sheet: `Options`** (sheet 6). Per-option-trade view, similar to Phase 4a's `MF Picks`:

| Column | Notes |
|---|---|
| trade_id | first 8 chars |
| straddle_id | populated only for proactive straddle legs |
| underlying | NIFTY / BANKNIFTY |
| strike | float |
| expiry | date |
| option_type | CE / PE |
| direction | always BUY in v1 |
| source | translation / proactive |
| sector | translation source's sector (NULL for proactive) |
| picked_at | datetime |
| entry_premium | float |
| current_premium | float |
| lot_size | 50 / 15 |
| lots | 1 |
| notional_inr | entry × lot_size × lots |
| status | open / closed_target / closed_stop / closed_time / closed_data_lost |
| days_to_expiry | int |
| days_held | int |
| pnl_pct | for closed: realized; for open: unrealized |
| pnl_inr | same |
| exit_premium | nullable |
| exit_reason | nullable |

Aggregates at the bottom: total positions, win rate, mean realized P&L %, total realized P&L ₹, mean days-to-expiry at pick.

**Existing sheets:**
- `Open Positions` & `Closed Positions` already have `asset_class` (4a). Option rows show synthetic option ID in `ticker` column.
- `Per-Cell Summary` stays equity-only (already filtered in 4a).
- `Daily Equity Curve` includes option P&L automatically.
- `MF Picks` unchanged.

### `mark_to_market_job` — three-way dispatch

```python
if trade.asset_class == 'option':
    price = chain_fetcher.get_option_premium(
        trade.option_underlying, trade.option_strike,
        trade.option_expiry, trade.option_type,
    )
elif trade.asset_class == 'mf':
    price = get_nav(trade.mf_scheme_code)
else:
    price = get_close_price(trade.ticker)
```

Three branches; clean.

---

## Error handling & edge cases

### NSE option chain failures

| Failure | Response |
|---|---|
| Network timeout / 5xx | Retry once with 2s backoff; on second failure, fall back to cached chain from earlier today, else `None`. |
| 401 Unauthorized | Logged at WARNING. Translation/proactive jobs skip until headers updated. |
| Malformed JSON / missing `underlyingValue` | Log + skip. |

### Strike / expiry / premium edge cases

| Case | Response |
|---|---|
| ATM strike not present in chain | Walk to nearest ±1 strike that IS present; log to `brain_run_log`. |
| Requested expiry > longest available | Use longest available. Log. |
| Requested expiry < shortest available (rare midnight-edge) | Use shortest available. Log. |
| Option contract exists but `lastPrice = 0` (illiquid) | Skip. No position opened. |
| Spot exactly halfway between strikes | Python `round()` (banker's rounding). |

### MTM edge cases

| Case | Response |
|---|---|
| MTM ran post-expiry (we missed the close) | `status='closed_data_lost'`, `exit_premium=0`, `exit_reason='post_expiry_zero'`. P&L = -100% of entry. |
| `get_option_premium` returns `None` (contract gone) | After 3 consecutive failures, force-close at last known premium with `closed_data_lost`. |
| MTM late but should have hit expiry-day-minus-1 | Next MTM run sees `today >= expiry - 1` → triggers time exit normally. |

### Brain `time_horizon_days` edge cases

- `None` → default to 5 days (weekly). Log warning.
- `0` → use shortest available expiry. Log.
- `>90` → use longest available expiry. Log.

### NSE holiday calendar

We don't maintain it manually. `pick_expiry()` uses NSE's `get_available_expiries()` which already accounts for holidays.

### Schema migration

Local dev DB needs `rm test.db && python -m src.data.database` after the schema task. Tests use in-memory SQLite, unaffected.

---

## Testing strategy

### `tests/unit/`

- **`test_phase4b_tables.py`** — 7 new option columns on `BrainCall` and `PaperTrade` exist with correct nullability and defaults.
- **`test_chain_fetcher.py`** — NSE responses mocked via `respx`. Cache hit/miss, 401 handling, missing strike, malformed JSON, `get_underlying_spot`, `get_available_expiries`, `get_option_premium` per contract.
- **`test_strike_picker.py`** — Table-driven for `pick_atm_strike` (NIFTY 50-pt rounding, BankNIFTY 100-pt rounding, edge cases), `underlying_for_sector` (Banking → BankNIFTY, others → NIFTY, Commodities → None), `pick_expiry` (5d weekly, 12d bi-weekly, 25d monthly, edge cases).
- **`test_translation_job.py`** — Seed high/low conviction BrainCalls; verify only high-conv equity calls trigger option emit; cooldown skips duplicates; Commodity calls skip; per-call exception isolation.
- **`test_proactive_job.py`** — Mock NSE chain; verify CE+PE legs emitted with shared `straddle_id`; skip if straddle for this expiry already exists; per-underlying isolation.
- **`test_mtm_options_dispatch.py`** — Verify `mark_to_market_job` routes `asset_class='option'` to `chain_fetcher.get_option_premium`, not yfinance/mfapi.
- **`test_email_templates_options.py`** — "Options Today" section renders only when option calls exist; closed_today includes options; instant_email criteria excludes `asset_class='option'`.
- **`test_ledger_writer_options.py`** — New `Options` sheet (sheet 6) exists with expected columns and aggregates; option rows visible in Open/Closed sheets.

### `tests/integration/`

- **`test_phase4b_translation_e2e.py`** — Seed `tier=1, Confirmed, conv=0.85, sector=IT` BrainCall → run `option_translation_job` with mocked NSE chain → verify 1 NIFTY ATM CE PaperTrade opened with weekly expiry (since default brain time_horizon=5d). Run `mark_to_market_job` with mocked higher premium → verify position MTMs. Spike premium past +100% target → verify position closes at target.
- **`test_phase4b_proactive_straddle_e2e.py`** — First Monday of month → run `option_proactive_job` with mocked NSE chain → verify 4 PaperTrades opened (NIFTY CE, NIFTY PE, BankNIFTY CE, BankNIFTY PE) with shared `straddle_id` per underlying. Time-warp to expiry-day-minus-1 → run MTM → verify all 4 close with `exit_reason='closed_time'`.
- **`test_phase4b_cooldown.py`** — Two same-sector high-conviction calls in same hour → run translation job → verify only 1 option position opened (cooldown blocks second).

### Out of scope for tests

- **Real NSE chain** — `respx`-mocked. NSE rate-limits aggressively from CI.
- **Real settlement-day pricing** — we close 1 day before expiry to avoid this entirely.
- **Greeks** — out of scope for v1.
- **Multi-leg strategies beyond straddles** — strangles, spreads, condors out.
- **NSE holiday calendar correctness** — delegated to NSE's served expiry list.

---

## Verification (end-to-end)

```bash
# 1. All test layers green
pytest tests/unit/ tests/integration/ -q

# 2. Boot API; scheduler starts with 10 jobs
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 10 jobs (Phase 4a's 8 + option_translation + option_proactive)

# 3. Manual translation trigger (uses real NSE option chain — small quota)
python -c "from src.options.translation_job import option_translation_job; option_translation_job()"
sqlite3 test.db "SELECT option_underlying, option_strike, option_type, option_expiry, entry_price FROM brain_calls WHERE asset_class='option' ORDER BY timestamp DESC LIMIT 10;"

# 4. Manual proactive trigger
python -c "from src.options.proactive_job import option_proactive_job; option_proactive_job()"
# Expect 4 BrainCall + 4 PaperTrade rows added (NIFTY CE/PE, BankNIFTY CE/PE)

# 5. MTM
python -c "from src.notifier.jobs import mark_to_market_job; mark_to_market_job()"
# Open ledger.xlsx — 6 sheets, "Options" populated

# 6. Digest
python -c "from src.notifier.jobs import daily_digest_job; daily_digest_job()"
# Inbox: digest with "Options Today" section + closed-today table includes options
```

### Definition of done for Phase 4b-i

- All test layers green.
- `uvicorn src.main:app` boots; `/scheduler/status` shows **10 jobs**.
- High-conviction equity BrainCall on a non-Commodity sector triggers `option_translation_job` within 5 min → opens NIFTY (or BankNIFTY for Banking) ATM option position with horizon-matched expiry.
- First Monday of the month at 09:30 IST: `option_proactive_job` opens 4 paper-trades (NIFTY+BankNIFTY × CE+PE) with shared `straddle_id` per underlying.
- `mark_to_market_job` daily MTMs all open option positions via NSE chain.
- Daily digest includes "Options Today" section on days with option opens.
- `ledger.xlsx` has new `Options` sheet (sheet 6) populated.
- Position closes at `expiry - 1 day` if no earlier stop/target trigger.
- Cooldown prevents duplicate `(underlying, strike, expiry, CE/PE)` positions.
- Translated option calls do **not** generate their own instant emails (only equity-class calls do).

---

## Out of scope (deferred)

- **Phase 4b-ii — Stock options** (separate spec; many underlyings, varying lot sizes)
- **Phase 4c — 60/20/20 allocation enforcement** (small follow-up)
- **Frontend** — after 4c
- **Real-money execution** — forever out
- **Greeks (delta/theta/vega) for sizing or exits** — pure premium-based v1
- **Multi-leg strategies beyond straddles** — strangles, butterflies, spreads, condors
- **Writing/shorting options** — always BUY in v1
- **Stock options** — 4b-ii follow-up
- **Equity option chain (single-name options)**
- **Currency options**
- **Cross-asset hedge sizing**
