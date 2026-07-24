# Value-capped position sizing + tighter stop/target — design

- **Date:** 2026-07-24
- **Status:** Approved (pending spec review)
- **Scope:** Equity paper trades only

## Problem

Two coupled issues surfaced from the live paper portfolio:

1. **Positions are too large and fill the book.** The risk-based sizing formula
   (`RISK_PER_TRADE_INR ÷ stop-distance`, capped at `MAX_NOTIONAL_INR` = ₹2L)
   produces ₹1–2L positions. Eight open trades deployed ~₹989k of the ₹10L
   capital, and the approval cash gate reserves a full ₹2L per incoming trade,
   so `989,756 + 200,000 > 1,000,000` blocked every new trade with
   "capital fully deployed (cash cap)". The book effectively caps at ~8 trades.

2. **Stop/target bands are too wide.** The brain emits levels like entry 502,
   stop 460 (−8.4%), target 550 (+9.6%). That is far more room than intended.

## Goals

- Cap every equity trade at a small, predictable notional (₹10k) and share count
  (50), decoupling position size from the arbitrary share price and from the
  stop distance.
- Let the ₹10L book hold ~100 concurrent positions (₹10L ÷ ₹10k), curing the
  early "book full" block.
- Cap stop/target width to a tight band while preserving genuinely tighter
  levels the brain produced.
- Start the new regime from a clean slate by realising the 8 legacy positions.

## Non-goals / out of scope

- **Options & MCX** keep their existing lot-based sizing and
  `compute_option_levels`. This spec does not touch them.
- **Resizing** existing open trades. Legacy positions are closed, not resized.
- The `proactive_scan` token-waste fix (parked, tracked separately).

## Design

Four coupled changes. Changes 1–3 alter how new equity trades open; change 4 is
a one-time migration action.

### 1. Value-capped equity sizing

Replace `_risk_based_quantity` (`src/notifier/ledger.py:52`) with a
value-capped rule for equity:

```
qty = min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / price))
```

- Quantity becomes an **integer** (floor), which is more realistic than the
  current fractional share count.
- `qty == 0` (i.e. one share already exceeds `MAX_TRADE_VALUE_INR`, e.g. MRF /
  Page Industries) → **skip the trade**: `open_trade` returns `None` and logs
  the skip. No partial/over-budget fill.
- `notional = qty * price` (always ≤ ₹10k).
- The stop distance no longer affects sizing, so the "tighter stop → bigger
  position" coupling is gone.

Sizing is called at `open_trade` (`ledger.py:173`) **after** levels are
finalised. It no longer needs `stop_loss` as an input.

### 2. Shrink the cash-gate reservation

The approval cash gate (`src/options/approval.py:104`) reserves
`MAX_NOTIONAL_INR` (₹2L) per incoming trade. Change the reserved amount to
`MAX_TRADE_VALUE_INR` (₹10k) so the gate math matches actual position size:

```
invested_inr(db) + MAX_TRADE_VALUE_INR > CAPITAL_INR   → block
```

At ₹10k reservation the book holds ~100 positions before the gate trips. This
is the change that actually cures the original "book full" symptom.

### 3. Stop/target clamp (mechanism A — clamp, don't replace)

Add a clamp step in `open_trade` immediately after `_ensure_oriented_levels`
(`ledger.py:169-171`) and before sizing. For BUY/SELL trades, clamp each side
independently against the **actual fill**:

- **Stop:** distance capped at `MAX_STOP_PCT` (3%) and floored at
  `MIN_STOP_PCT` (1%). A brain stop tighter than the cap passes through; wider
  is pulled in to 3%; tighter than 1% is pushed out to 1% (guards instant
  stop-outs).
- **Target:** distance capped at `MAX_TARGET_PCT` (6%). Tighter passes through;
  wider is pulled in.
- Direction-aware: BUY stop below / target above fill; SELL mirrored.
- Because each side clamps independently, risk:reward may drift from 1:2 (e.g.
  a −2% brain stop with a +9% target clamps to −2% / +6% = 1:3). Intended.

REVERSE and other non-BUY/SELL directions are left untouched (they do not
auto-exit on price), consistent with `_ensure_oriented_levels`.

### 4. Realise all open positions (one-time)

A one-time action closes the 8 currently-open equity trades at their current
market price via a new `PaperTradeLedger.close_for_model_reset(trade, price)`
that delegates to `_close(trade, price, reason="closed_model_reset")`.

- Booked P&L at time of writing: net ≈ **−₹4,780** across the 8 trades; frees
  ~₹984k.
- Status/reason is `closed_model_reset`, which is deliberately **not** added to
  `src/analysis/performance_report.py` `CLOSED_STATUSES` (lines 30-35). The
  report filters `status.in_(CLOSED_STATUSES)`, so these trades are
  automatically excluded from the win-rate / expectancy scorecard — **no report
  code changes required**.
- Delivered as a small, idempotent script `scripts/realise_open_positions.py`
  (alongside the existing `scripts/morning_refresh.ps1`) that fetches the
  current price per open trade and closes it. Re-running is a no-op once nothing
  is `status="open"`.

## Configuration (new env vars)

| Var | Default | Meaning |
|---|---|---|
| `LEDGER_MAX_TRADE_VALUE_INR` | `10000` | Max notional per equity trade |
| `LEDGER_MAX_QTY` | `50` | Max shares per equity trade |
| `LEDGER_MAX_STOP_PCT` | `0.03` | Max stop distance off fill |
| `LEDGER_MIN_STOP_PCT` | `0.01` | Min stop distance off fill |
| `LEDGER_MAX_TARGET_PCT` | `0.06` | Max target distance off fill |

`RISK_PER_TRADE_INR` and `MAX_NOTIONAL_INR` are no longer used to size or gate
equity trades. `MAX_NOTIONAL_INR` may remain defined but is dropped from the
sizing/gating paths above.

## Integration points

| Concern | File / symbol |
|---|---|
| Equity sizing | `src/notifier/ledger.py` `_risk_based_quantity` → new value-capped fn |
| Sizing call site | `src/notifier/ledger.py:173` (`open_trade`) |
| Level clamp | new `_clamp_levels`, called in `open_trade` after `_ensure_oriented_levels` |
| Skip on qty 0 | `open_trade` returns `None` |
| Cash gate | `src/options/approval.py:104` |
| Realise action | new `close_for_model_reset` + `scripts/` entrypoint |

## Edge cases

- **1 share > ₹10k** → skip (qty 0, `open_trade` returns None, logged).
- **Cheap stock** (₹50) → 50-share cap binds, position ₹2,500 (< ₹10k), by
  design (option A: hard qty cap, capital left idle on cheap names).
- **Missing brain levels** → `_ensure_oriented_levels` already derives a band;
  the clamp then holds it within the caps.
- **Clamp floor** prevents a near-zero brain stop from instant-closing.
- **Realise re-run** → idempotent (only acts on `status="open"`).

## Testing

Unit tests (extend `tests/unit/`):

- **Sizing:** cheap (qty cap binds), mid (value cap binds), boundary (price =
  ₹200 → exactly 50 sh / ₹10k), expensive (price > ₹10k → qty 0 → skip),
  integer-floor behaviour.
- **Clamp:** wide stop clamps to 3%, wide target clamps to 6%, tighter brain
  levels pass through, sub-1% stop floored to 1%, BUY vs SELL orientation,
  REVERSE untouched.
- **Cash gate:** with ₹10k reservation, N open trades below capital still admit
  a new trade; gate trips only near ₹10L deployed.
- **Realise:** closes open trades with `closed_model_reset`, books correct P&L,
  no-op on second run.

## Rollout

1. Land changes 1–3 + tests on the branch.
2. Run the realise script once (change 4) to flatten the legacy book.
3. New trades open under the value-capped / clamped regime automatically on the
   next `instant_emit` + `auto_approve` cycle.
