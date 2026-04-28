# Allocation Guard (60/20/20) — Design

**Date:** 2026-04-28
**Status:** Approved, pending implementation plan
**Phase:** 4c (allocation enforcement; protects the live equity + MF + options pipelines)

## Background

Phases 1–4b shipped a fully-autonomous paper-trading pipeline with three
asset classes and six distinct trade-opening sites:

| Asset class | Open helper | Caller jobs | Notional sizing |
|---|---|---|---|
| equity | `PaperTradeLedger.open_trade()` | `instant_emit_job` | Fixed `TRADE_SIZE_INR=₹10,000` |
| mf | `PaperTradeLedger.open_trade()` (asset_class mutated post-call) | `mf_scan_job` | Fixed `TRADE_SIZE_INR=₹10,000` |
| option (index) | `open_option_trade()` | `option_translation_job`, `option_proactive_job` | Variable: `premium × lot_size × lots` |
| option (commodity) | `open_option_trade()` | `commodity_option_emit_job`, `commodity_proactive_job` | Variable: same formula |

Every trade-opening path today is unconditional: if the brain emits a
high-conviction call and a live quote exists, a trade opens. There is no
portfolio-level cap. As a result, a high-news-volume day could fill the
ledger with 100+ open positions across asset classes with no upper bound
on aggregate exposure.

This phase adds a 60/20/20 cap on open notional per asset class — the
single most important risk control gap before the system goes live.

## Scope

**In scope:**
- New module `src/ledger/allocation_guard.py` with `current_exposure()` and
  `can_open()` pure functions, plus per-class cap constants.
- New `src/ledger/__init__.py` (empty package marker).
- Modify all 6 trade-opening call sites to consult `can_open()` before
  opening; on `False`, increment a per-job `skipped_cap` counter and continue.
- Update each affected job's `scheduler_job_runs.summary` format to include
  the new `N cap_exceeded` token.
- Optional: a one-line warning at module load if env-configured percentages
  are misconfigured (any `*_PCT > 1.0` or sum > 1.0).

**Out of scope (deferred):**
- Mark-to-market-floating cap (Option B from the brainstorm — caps move with
  portfolio equity). Fixed-base cap is enough until the limitation actually
  bites.
- Splitting the option bucket into separate NSE-options-10% and
  MCX-options-10%. Combined under `asset_class='option'` for now.
- Resize-down semantics (Option B from over-cap brainstorm). Hard-skip is
  consistent across all three asset classes.
- Daily-digest email addition showing portfolio-level allocation. Separate
  scope creep; revisit if user finds the per-job summaries insufficient.
- Helper-side enforcement (changing `open_trade`/`open_option_trade` to
  return None on cap-exceeded). Caller-side keeps the helpers' contracts
  unchanged.
- Schema changes. None required — `paper_trades.notional_inr` and
  `paper_trades.asset_class` already populated on every trade.

## Non-Goals

- Per-sector caps (e.g., max 30% in any one equity sector). Different concern,
  separate phase if ever needed.
- Per-broker exposure caps. Single-broker today (Upstox only).
- Pluggable allocation policy. One hard-coded 60/20/20 split; if we ever need
  to A/B test, refactor then.

## Architecture

```
.env (or defaults)
  LEDGER_STARTING_CAPITAL_INR=1000000   ← already exists, ₹10L default
  ALLOCATION_EQUITY_PCT=0.60            ← new
  ALLOCATION_MF_PCT=0.20                ← new
  ALLOCATION_OPTION_PCT=0.20            ← new
                              │
                              ▼
src/ledger/allocation_guard.py
   current_exposure(db) -> dict[str, float]
   can_open(db, asset_class, notional) -> bool
   _CAPS = {"equity": ₹6L, "mf": ₹2L, "option": ₹2L}  (computed at module load)
                              │
                              ▼
   Called by every trade-opening site BEFORE the open:
     - src/notifier/jobs.py        (instant_emit equity path)
     - src/mf/job.py                (mf_scan)
     - src/options/translation_job.py  (index option translation)
     - src/options/proactive_job.py     (index option straddle, both legs)
     - src/options/commodity_job.py     (commodity emit + commodity proactive)
                              │
                              ▼
   Existing PaperTradeLedger.open_trade() and open_option_trade() — UNCHANGED
```

### Module: `src/ledger/allocation_guard.py`

Single source of truth for portfolio-level allocation rules. Pure functions
— no module state beyond computed constants at import time.

```python
"""
Per-asset-class allocation guard.

Caps total open notional at 60% equity / 20% MF / 20% options of
LEDGER_STARTING_CAPITAL_INR (default ₹10L). All percentages overridable via
ALLOCATION_*_PCT env vars.
"""
import logging
import os
from sqlalchemy.orm import Session
from sqlalchemy import func

from src.data.database import PaperTrade


logger = logging.getLogger(__name__)


STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))

EQUITY_PCT = float(os.getenv("ALLOCATION_EQUITY_PCT", "0.60"))
MF_PCT     = float(os.getenv("ALLOCATION_MF_PCT", "0.20"))
OPTION_PCT = float(os.getenv("ALLOCATION_OPTION_PCT", "0.20"))

# Module-load sanity check — log if misconfigured but don't crash
_total_pct = EQUITY_PCT + MF_PCT + OPTION_PCT
if _total_pct > 1.0 or any(p > 1.0 for p in (EQUITY_PCT, MF_PCT, OPTION_PCT)):
    logger.warning(
        "[allocation_guard] misconfigured caps: equity=%.2f mf=%.2f option=%.2f "
        "(sum=%.2f) — caps may exceed total capital",
        EQUITY_PCT, MF_PCT, OPTION_PCT, _total_pct,
    )

CAPS = {
    "equity": STARTING_CAPITAL_INR * EQUITY_PCT,
    "mf":     STARTING_CAPITAL_INR * MF_PCT,
    "option": STARTING_CAPITAL_INR * OPTION_PCT,
}


def current_exposure(db: Session) -> dict[str, float]:
    """
    Sum of notional_inr for status='open' trades, grouped by asset_class.
    Returns dict with keys 'equity', 'mf', 'option' — zero for missing classes.
    """
    rows = (db.query(PaperTrade.asset_class,
                     func.coalesce(func.sum(PaperTrade.notional_inr), 0.0))
              .filter(PaperTrade.status == "open")
              .group_by(PaperTrade.asset_class)
              .all())
    out = {"equity": 0.0, "mf": 0.0, "option": 0.0}
    for asset_class, total in rows:
        if asset_class in out:
            out[asset_class] = float(total)
    return out


def can_open(db: Session, asset_class: str, notional: float) -> bool:
    """
    True if opening a new trade of `notional` INR in `asset_class` would
    keep the per-class total at-or-under its cap. False if it would breach.
    Unknown asset_class returns False defensively.
    """
    if asset_class not in CAPS:
        logger.warning("[allocation_guard] unknown asset_class=%s", asset_class)
        return False
    cap = CAPS[asset_class]
    current = current_exposure(db)[asset_class]
    return (current + notional) <= cap
```

### Caller-side integration (per call site)

Every trade-opening site gets a 4-line guard insertion before the existing
`open_*_trade(...)` call. Pattern:

```python
from src.ledger.allocation_guard import can_open

# inside the per-call loop:
if not can_open(db, asset_class="equity", notional=TRADE_SIZE_INR):
    skipped_cap += 1
    logger.info(
        "[%s] cap exceeded for %s; skipping call %s",
        job_name, "equity", call.call_id,
    )
    continue

ledger.open_trade(call, current_price=price)
opened += 1
```

For options, `notional = premium * lot_size * lots` — caller computes
once before the guard check.

### Run-summary additions

Each job that opens trades adds a new `cap_exceeded` token to its
`scheduler_job_runs.summary` format. For example, `option_translation_job`'s
current format:

```
"{emitted} emitted; skipped: {x} low_conv, {y} already, {z} cooldown, {w} no_quote"
```

Becomes:

```
"{emitted} emitted; skipped: {x} low_conv, {y} already, {z} cooldown, {w} no_quote, {c} cap_exceeded"
```

Same pattern for the other 4 jobs that emit trades. Token name is
deliberately consistent (`cap_exceeded`) so a user can grep all
`/scheduler/runs` summaries for it.

## Configuration

`.env` additions (all optional with defaults):

```bash
# Allocation caps as fraction of LEDGER_STARTING_CAPITAL_INR
# Default: 60% equity, 20% MF, 20% options. Sum must be <= 1.0.
ALLOCATION_EQUITY_PCT=0.60
ALLOCATION_MF_PCT=0.20
ALLOCATION_OPTION_PCT=0.20
```

`LEDGER_STARTING_CAPITAL_INR` already exists (defined in
`src/notifier/ledger.py:26`); allocation_guard reads the same env var so
the two modules stay in sync.

## Failure handling

The guard is a pure function with one read-only DB query. Failure modes:

- **DB error** (rare — same SQLite the rest of the system uses): propagates
  as exception; the caller's per-call try/except logs and skips the call,
  same as today's no-quote / cooldown failures.
- **Misconfigured `*_PCT` env vars** (sum > 1.0, or any individual > 1.0):
  module-load warning logged; system continues with the misconfigured
  values. We don't fail-closed because that would brick the system on a
  typo'd config.
- **Unknown `asset_class` argument**: `can_open` logs a warning and returns
  `False`. Defensive — callers should never pass an unknown class, but if
  they do, fail-safe (skip the trade) is correct.

## Testing strategy

### Unit tests (`tests/unit/test_allocation_guard.py`, ~10 tests)

Each test seeds an empty in-memory DB (using `in_memory_db` fixture from
`tests/conftest.py`), inserts PaperTrade rows directly to set up exposure,
then calls `current_exposure` or `can_open`.

1. `test_current_exposure_empty_db_returns_zeros` — no trades → all 0.0
2. `test_current_exposure_sums_open_trades_per_asset_class`
3. `test_current_exposure_ignores_closed_trades`
4. `test_current_exposure_handles_unknown_asset_class_gracefully` — a row
   with `asset_class='currency'` (hypothetical) doesn't crash, just isn't
   in the returned dict
5. `test_can_open_returns_true_when_well_under_cap`
6. `test_can_open_returns_false_when_would_exceed_cap`
7. `test_can_open_returns_true_at_exact_boundary` (e.g., exposure ₹5.99L,
   adding ₹10K → exactly ₹6L → True; the `<=` semantic)
8. `test_can_open_returns_false_when_already_over_cap` — defensive; cap
   was breached somehow (e.g., env reconfigured to lower value), no new
   opens allowed
9. `test_can_open_unknown_asset_class_returns_false`
10. `test_misconfigured_pct_env_vars_log_warning_at_import`

### Modified existing job tests

Each of the 5 affected job tests gets one new test verifying the
`cap_exceeded` skip path:

- `tests/unit/test_instant_emit_job.py` — `test_instant_emit_skips_when_equity_cap_exceeded`
- `tests/unit/test_mf_scan_job.py` — `test_mf_scan_skips_when_mf_cap_exceeded`
- `tests/unit/test_translation_job.py` — `test_translation_skips_when_option_cap_exceeded`
- `tests/unit/test_proactive_job.py` — `test_proactive_skips_when_option_cap_exceeded`
- `tests/unit/test_commodity_job.py` — `test_commodity_emit_skips_when_option_cap_exceeded`

Pattern: pre-fill `paper_trades` with enough open trades to push the
relevant class to its cap, run the job, assert the new trade did NOT open
and the summary contains `cap_exceeded`.

### Integration test (`tests/integration/test_phase4c_e2e.py`)

End-to-end portfolio behavior:
- Seed 60 high-conviction equity calls (each at ₹10K notional → ₹6L total
  fits exactly at ₹6L cap)
- Fire `instant_emit_job`
- Assert exactly 60 trades opened
- Seed 1 more equity call
- Fire job again, advance the timestamp filter
- Assert 0 new trades opened, summary shows `1 cap_exceeded`
- Close 1 of the 60 trades (manual DB update simulating a profit-take)
- Fire job again
- Assert exactly 1 new trade opened (headroom freed)

### What we're NOT testing

- Live broker call-to-cap interaction (no live calls in CI)
- Cap behavior under concurrent multi-job execution — the scheduler runs
  jobs sequentially via APScheduler's default executor, so concurrent
  execution of two cap-checking jobs isn't a real failure mode today

## Implementation order

1. `src/ledger/__init__.py` + `src/ledger/allocation_guard.py` + unit tests
   (foundation; no callers wired yet)
2. Wire `instant_emit_job` (equity path) + caller test
3. Wire `mf_scan_job` (MF path) + caller test
4. Wire `option_translation_job` (index option translation) + caller test
5. Wire `option_proactive_job` (index option straddle, both CE+PE legs) +
   caller test
6. Wire `commodity_option_emit_job` (commodity translation) + caller test
7. Wire `commodity_proactive_job` (commodity straddle, both legs) + caller
   test
8. Integration test
9. Update `.env.example` with the three new optional `ALLOCATION_*_PCT` keys

Steps 2-7 are independent and could in principle ship in parallel, but
sequencing them in single-purpose commits keeps each diff small and
reviewable. Each commit lands the wiring + the corresponding test.

## Out-of-band: future expansions

Not blocking this work, but worth flagging:

- **Floating cap on portfolio-equity** (Option B from the brainstorm) becomes
  more interesting once the strategy actually compounds returns. Today's
  fixed-base cap is fine for paper trading.
- **Daily-digest allocation snapshot** ("equity 95%, MF 12%, options 47%")
  would help the user understand why caps are binding without grepping
  scheduler runs. One-line addition to `email_templates.py`. Worth doing
  after a few weeks of live data to see if the per-job summaries are
  enough.
- **Per-sector caps** (max 30% in any one equity sector) is a different
  risk control entirely; would need a 4th set of env vars and per-sector
  exposure tracking. Defer until allocation_guard's behavior is well
  understood.
