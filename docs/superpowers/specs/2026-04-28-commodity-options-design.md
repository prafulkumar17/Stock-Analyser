# Commodity Options (Phase 4b-iii) — Design

**Date:** 2026-04-28
**Status:** Approved, pending implementation plan
**Phase:** 4b-iii (extends Phase 4b-i index options to MCX commodity options)

## Background

Phase 4b-i shipped index-option translation + monthly proactive straddles for
NIFTY and BankNIFTY. Phase 4b-ii replaced the broken NSE chain fetcher with
the Upstox broker API. Both are functionally complete; live smoke testing is
gated on user-side Upstox onboarding.

Throughout that work, commodity-typed `BrainCall` rows (`ticker = MCX_GOLD`,
`MCX_CRUDE`, etc.) were dropped on the floor by `option_translation_job`
because `underlying_for_sector("Commodities")` returns `None` with the
comment "No MCX index option in NSE chain". The brain is already capable of
producing these calls — `src/brain/universe.py:28-44` recognizes `MCX_*`
symbols as valid asset hints, and `src/brain/universe_data/mcx_commodities.json`
catalogs ten of them — but nothing downstream consumes them.

This phase adds an MCX-aware execution path so that high-conviction
commodity calls produce real commodity-option positions, plus a monthly
proactive straddle on each supported commodity to mirror the NIFTY/BankNIFTY
proactive pattern.

## Scope

**In scope:**
- New module `src/options/commodity_job.py` containing two job functions:
  `commodity_option_emit_job()` (5-min interval) and
  `commodity_proactive_job()` (first Monday of month at 09:30 IST).
- Extend `src/options/chain_fetcher.py`'s `_INSTRUMENT_KEY` map with the two
  MCX entries (Goldm + Crudeoilm).
- Extend `src/options/strike_picker.py` so `pick_atm_strike` handles per-
  commodity strike intervals and `pick_expiry` understands commodity-only-
  monthly expiry cadence.
- Register both new jobs in `src/scheduler/scheduler.py` (job count 10 → 12).
- New tests: `tests/unit/test_commodity_job.py`, additions to existing
  strike_picker and chain_fetcher tests, one new integration test
  `tests/integration/test_phase4biii_e2e.py`.
- One-line setup note in `docs/setup-upstox.md` about MCX segment activation.

**Out of scope (deferred):**
- Full-size Gold (1 kg) or Crude (100 barrels) contracts — mini variants
  only. Promoting to full-size later is a one-line constant change.
- The other 8 cataloged MCX commodities (Silver, NatGas, Copper, Zinc,
  Aluminium, Nickel, Lead, Cotton). Add later if news activity warrants.
- New asset class for commodity options. Existing `asset_class='option'`
  is reused; commodity rows distinguished by `option_underlying` starting
  with `MCX_`.
- Mark-to-market changes — the MTM dispatcher in `notifier/jobs.py`
  already routes any `asset_class='option'` through `chain_fetcher.get_option_premium`,
  which works automatically once `_INSTRUMENT_KEY` knows the commodity.
- Email template / ledger writer changes — commodity options surface as
  more rows in the existing options sheet/section.
- Brain changes. The brain already emits `MCX_*` calls (verify via your own
  `git log -p src/brain/ripple_expander.py` review before merging — if the
  brain rarely emits commodity calls in practice, the emit job sits idle
  but does no harm).

## Non-Goals

- A pluggable per-commodity policy engine. Two commodities, two hardcoded
  contract specs. If we ever need 5+, revisit.
- Cross-commodity correlation reasoning (e.g., crude rallies → emit calls
  on natural gas). That's a brain-pipeline question, not an execution one.
- Order routing to Upstox's actual MCX trading endpoint. Paper-only.

## Architecture

```
src/brain/...  (already emits MCX_GOLD / MCX_CRUDE BrainCalls)
        │
        ▼
src/options/commodity_job.py   ──── consumes MCX_* BrainCalls
   commodity_option_emit_job()        atomically inserts BrainCall + PaperTrade
   commodity_proactive_job()          opens straddles on first Monday of month
        │
        ▼
src/options/chain_fetcher.py    (extended _INSTRUMENT_KEY only — public API unchanged)
   get_underlying_spot, get_available_expiries, get_option_premium
        │
        ▼
src/broker/upstox_client.py     (no changes — already returns whatever the chain endpoint serves)
```

### Module: `src/options/commodity_job.py`

Single source of truth for commodity contract specs:

```python
COMMODITY_SPECS = {
    "MCX_GOLD":  {"upstox_underlying": "MCX_GOLDM",     "lot_size": 100, "strike_interval": 100},
    "MCX_CRUDE": {"upstox_underlying": "MCX_CRUDEOILM", "lot_size": 10,  "strike_interval": 10},
}
```

The brain emits conceptual names (`MCX_GOLD`, `MCX_CRUDE`); this module maps
them to the trading-variant names (`MCX_GOLDM`, `MCX_CRUDEOILM`). Future
"promote to full-size" is a one-line spec change.

#### `commodity_option_emit_job()` — every 5 minutes

Same shape as `src/options/translation_job.option_translation_job` but with
commodity-specific filters:

1. Read last successful run timestamp from `scheduler_job_runs` (1-hour
   fallback for first run)
2. Query `BrainCall` since that timestamp where `ticker IN ("MCX_GOLD", "MCX_CRUDE")`,
   `tier_depth==1`, `tier_conflict=='Confirmed'`, `conviction>=0.75`
3. For each candidate:
   - Skip if `_already_emitted(call.call_id)` (article_id
     `f"option-commodity-{call.call_id}"` exists)
   - Look up `spec = COMMODITY_SPECS[call.ticker]`
   - `spot = get_underlying_spot(spec["upstox_underlying"])` — skip on None
   - `expiry = pick_expiry(spec["upstox_underlying"], call.time_horizon_days, today)` — skip on None
   - `strike = pick_atm_strike(spec["upstox_underlying"], spot)`
   - `option_type = "CE" if call.direction == "BUY" else "PE"`
   - Skip if `_has_open_option(...)` — cooldown-dedup
   - `premium = get_option_premium(...)` — skip if None or ≤0
   - Build `BrainCall` row with:
     - `article_id = f"option-commodity-{call.call_id}"`
     - `ticker = f"{upstox_underlying}-{int(strike)}-{option_type}-{expiry.isoformat()}"`
     - `asset_class = "option"`
     - `option_underlying = upstox_underlying`
     - `option_lot_size = spec["lot_size"]`, `option_lots = 1`
   - `db.add(option_call)` then atomic try/rollback around `open_option_trade(...)`
4. Write `scheduler_job_runs.summary` in the same format as 4b-i:
   `f"{emitted} emitted; skipped: {x} low_conv, {y} already, {z} cooldown, {w} no_quote"`

Per-call try/except wraps the body so one bad call doesn't kill the whole run.

#### `commodity_proactive_job()` — first Monday of month at 09:30 IST

Same shape as `src/options/proactive_job.option_proactive_job`:

1. For each commodity in `("MCX_GOLD", "MCX_CRUDE")`:
   - `spot = get_underlying_spot(spec["upstox_underlying"])` — skip on None
   - `expiry = _monthly_expiry(spec["upstox_underlying"], today)` — pick this
     month's monthly if >7 days out, else next month's
   - `strike = pick_atm_strike(...)` (same banker's rounding as index)
   - `straddle_id = uuid4().hex` (one per commodity, shared by CE+PE legs)
   - For each leg in `("CE", "PE")`:
     - Skip if `_has_open_option(...)`
     - Fetch premium; skip if None
     - `_emit_leg(...)` — same atomic-commit pattern as 4b-i, BrainCall +
       PaperTrade together, both legs share the straddle_id

End-state per first-Monday run: 4 new positions (Goldm CE/PE + Crudeoilm CE/PE),
each `quantity = lot_size × 1 lot`.

### Changes to `src/options/chain_fetcher.py`

Just extend the existing dict:

```python
_INSTRUMENT_KEY = {
    "NIFTY":          "NSE_INDEX|Nifty 50",
    "BANKNIFTY":      "NSE_INDEX|Nifty Bank",
    "MCX_GOLDM":      "MCX_FO|Goldm",         # NEW
    "MCX_CRUDEOILM":  "MCX_FO|Crudeoilm",     # NEW
}
```

The exact instrument key strings (case, separator, naming) are the only
unknown until the implementer's first live Upstox call. Upstox's
`/v2/option/contract` endpoint can confirm the canonical name if needed —
see Implementation Notes.

No other changes. The three public functions and three caches are
underlying-key-agnostic.

### Changes to `src/options/strike_picker.py`

Two extensions:

1. `pick_atm_strike(underlying, spot)` — currently has hardcoded `if/elif`
   for `NIFTY_STRIKE_INTERVAL` and `BANKNIFTY_STRIKE_INTERVAL`. Replace with
   a lookup against a single `STRIKE_INTERVALS` dict including the two new
   commodity entries. Banker's rounding logic unchanged.

2. `pick_expiry(underlying, time_horizon_days, today)` — currently has
   short-horizon (≤5d) → nearest weekly logic. Commodities have only
   monthly contracts. Add: if `underlying.startswith("MCX_")`, skip the
   short-horizon branch and always pick the earliest monthly expiry that's
   ≥ `today + time_horizon_days`. Falls back to the longest available if
   horizon exceeds the available chain.

`underlying_for_sector` is **not** modified. Commodity calls don't need it
— the new emit job consumes them by ticker prefix.

### Changes to `src/scheduler/scheduler.py`

Two new `add_job` calls in the same pattern as Phase 4b-i:

```python
sched.add_job(
    commodity_option_emit_job,
    IntervalTrigger(minutes=5),
    id="commodity_emit",
    coalesce=True, max_instances=1, replace_existing=True,
)
sched.add_job(
    commodity_proactive_job,
    CronTrigger(day="1-7", day_of_week="mon", hour=9, minute=30, timezone=IST),
    id="commodity_proactive",
    coalesce=True, max_instances=1, replace_existing=True,
)
```

Module docstring updated: 10 jobs → 12 jobs.

## Failure handling

Identical to Phase 4b-i: every Upstox failure (auth, network, malformed,
empty response) returns None / [] and the job records `no_quote` skips.
Loud `[upstox_client] AUTH FAILED — run upstox_login` for 401 still fires.

One MCX-specific failure mode to flag in setup docs: an Upstox app without
MCX segment enabled returns empty chain data indistinguishable from a
transient outage. Documented in setup-upstox.md as a one-time prerequisite.

## Configuration

No new env vars. Same `UPSTOX_*` keys as Phase 4b-ii.

`docs/setup-upstox.md` gets one new line under one-time setup:

> 4. **Enable MCX (Commodity Derivatives) segment** in your Upstox app's
>    Active Segments page, in addition to NSE Equity Derivatives.
>    Without this, commodity chain fetches return empty.

## Implementation Notes (for the implementer)

1. **First-call instrument-key validation.** Before writing the bulk of
   `commodity_job.py`, run a one-off `python -c "from src.broker.upstox_client
   import get_chain_for_expiry; from datetime import date; print(get_chain_for_expiry('MCX_FO|Goldm', date(2026,5,5)))"` to verify the
   instrument key string. If Upstox returns empty, try `MCX_FO|GOLDM`,
   `MCX_FO|gold-m`, etc. (Upstox docs are inconsistent on case.) Use
   `/v2/option/contract` to discover the canonical name if needed. Adjust
   `_INSTRUMENT_KEY` accordingly before continuing.

2. **MCX expiry calendar.** MCX commodity options expire monthly. Goldm
   typically expires on the 5th of the contract month, Crudeoilm on the
   last business day before the contract month. The implementer does NOT
   need to hardcode this — `get_available_expiries` returns whatever
   Upstox lists, and `pick_expiry` for MCX walks that list looking for the
   first one ≥ `today + horizon`.

3. **Naming the synthetic ticker.** The internal "synthetic" ticker for
   commodity option BrainCalls follows the same convention as 4b-i:
   `f"{underlying}-{int(strike)}-{option_type}-{expiry.isoformat()}"`. So a
   Goldm ATM CE expiring 2026-05-05 becomes `"MCX_GOLDM-65000-CE-2026-05-05"`.

4. **Don't extract a shared base class for translation/proactive jobs.**
   The two-file split (translation_job + proactive_job for index, plus
   commodity_job for both flavours of commodity) is intentional. Extracting
   a shared base would couple equity-translation and commodity-execution
   evolution; they'll diverge over time.

## Testing strategy

### New unit tests

- `tests/unit/test_commodity_job.py` (~15 tests):
  - `COMMODITY_SPECS` lookup correctness
  - `commodity_option_emit_job` happy path (mocked chain_fetcher; verifies
    BrainCall + PaperTrade insert with correct lot/strike/expiry/option_type)
  - Skip path for non-commodity tickers
  - Skip path for low conviction
  - Skip path for already-emitted (article_id-namespaced)
  - Skip path for cooldown
  - Skip path for None spot / None expiry / None premium
  - Per-call try/except: one bad call doesn't kill the run
  - Atomic-commit invariant: failure in `open_option_trade` rolls back
    BrainCall too (no ghost rows)
  - `commodity_proactive_job` happy path: 4 positions across 2 commodities,
    straddle_id shared per commodity
  - Proactive cooldown: re-running on same day creates 0 new positions
  - Last-success-timestamp filter

### Tests added to existing files

- `tests/unit/test_strike_picker.py` (+5 tests):
  - `pick_atm_strike("MCX_GOLDM", 65043)` → 65000 (₹100 interval)
  - `pick_atm_strike("MCX_CRUDEOILM", 6543)` → 6540 (₹10 interval)
  - `pick_expiry` for commodity uses earliest monthly ≥ horizon (no
    weekly short-horizon branch)
  - Unknown commodity returns None (defensive)

- `tests/unit/test_chain_fetcher.py` (+2 tests):
  - `get_option_premium("MCX_GOLDM", ...)` resolves to `MCX_FO|Goldm`
  - Unknown commodity (e.g. `"MCX_SILVER"`) returns None without HTTP

### New integration test

- `tests/integration/test_phase4biii_e2e.py`:
  - Seed an `MCX_GOLD` high-conviction BrainCall in the DB
  - Mock Upstox responses for spot, expiries, chain
  - Fire `commodity_option_emit_job()`
  - Assert: one new BrainCall (option), one new PaperTrade (open status,
    correct quantity, correct stop/target ratio applied)
  - Re-fire: assert 0 new (already-emitted dedup works)
  - Re-fire after manually setting the BrainCall older than 1 hour and
    bumping last-success timestamp: assert still 0 (already-emitted wins
    over since-time filter)

### No live broker test in CI

Same as 4b-i and 4b-ii — Upstox tokens are personal and rotate, can't
live in CI. Implementer does a manual smoke test post-implementation by
seeding a `MCX_GOLD` BrainCall and firing the emit job against real Upstox.

## Implementation order

1. `src/options/strike_picker.py` extensions + tests (foundation)
2. `src/options/chain_fetcher.py` `_INSTRUMENT_KEY` extension + tests
3. `src/options/commodity_job.py` — `commodity_option_emit_job` + tests
4. `src/options/commodity_job.py` — `commodity_proactive_job` + tests
5. `src/scheduler/scheduler.py` — register both jobs + module-docstring update
6. `tests/integration/test_phase4biii_e2e.py`
7. `docs/setup-upstox.md` — one-line MCX prerequisite

Steps 1-2 are foundation that doesn't depend on commodity_job. Steps 3-4
build commodity_job in two focused commits. Step 5 wires it into the
scheduler. Step 6 is the cross-cutting integration test. Step 7 is docs.

## Out-of-band: future expansions

Not blocking this work, but worth flagging:

- **Phase 4c (60/20/20 allocation guard)** becomes more important once
  commodity options ship — three asset classes now compete for capital.
- **Adding more commodities** (Silver, NatGas, Copper) is a `COMMODITY_SPECS`
  + `_INSTRUMENT_KEY` update with no architectural change. The brain side
  already recognizes them.
- **Promoting Goldm → Gold (full-size)** is a one-line constant change in
  `COMMODITY_SPECS`.
- **Cross-commodity straddles** (e.g. Crude PE + Gold CE as a hedge) are
  out of scope; would need a strategy layer above commodity_job.
