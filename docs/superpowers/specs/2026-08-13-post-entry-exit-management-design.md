# Post-Entry Position Management — Design

**Date:** 2026-08-13
**Status:** Design approved, ready for implementation planning

## Problem

Every exit level in the system is computed once, at open, from a price snapshot,
and never revised. Nothing changes its mind about an open position based on what
that position has actually done.

The cost is measurable. Across 374 closed trades the book reached
**+₹1,13,239 in peak unrealized profit** and converted it into **−₹16,854** —
₹1.3 lakh of giveback.

Capture rate by exit reason:

| Exit reason          |   n | peak unrealized |  booked | captured |
|----------------------|----:|----------------:|--------:|---------:|
| `closed_target`      |  38 |         +45,750 | +38,175 |  **83%** |
| `closed_time`        | 130 |         +35,543 |      +6 |   **0%** |
| `closed_stop`        |  88 |         +23,876 | −51,848 |        — |
| `closed_reverse`     | 103 |          +7,473 |    +729 |      10% |
| `closed_thesis_exit` |   8 |            +422 |  −4,090 |        — |

The fixed target captures 83%, which proves the machinery works when a level is
defined. Every other path captures nothing.

Supporting evidence:

- **45% of losing trades were up ≥0.5% at some point.** For `closed_stop`
  specifically the gain provably preceded the loss, because such a trade ends at
  its MAE — so a ratchet would definitively have caught it.
- **Winners barely dip.** Median winner MAE is −0.53%; median loser MAE is
  −3.04%. Entries are well-timed; winners do not need much room.
- **The pattern is still live.** On 2026-08-13, six option legs closed by the
  new 15:15 EOD rule had a combined peak of **+₹20,815** and booked **−₹1,185**
  — ₹22,000 of giveback in a single session, after all prior fixes shipped.

This is not an entry-quality problem. It is the absence of any mechanism to
protect an unrealized gain.

## Scope

**Phase 1 (this spec):**

1. A two-tier price-based exit: breakeven ratchet + proportional trailing stop.
2. A daily per-position snapshot of indicator and news state, recorded so that
   phase 2 can be evaluated against evidence rather than intuition.

**Explicitly out of scope:**

- Partial booking / scaling out — needs a schema migration for partial exits,
  changes the broker mirror and per-trade accounting in the performance report.
- ATR-scaled trail widths — the better long-run answer, deferred until measured.
- Indicator- or news-driven exits — cannot be backtested today (see below).

### Why price mechanics first

The tables that would let us validate an indicator- or news-driven exit are
empty: `position_analysis_results` (0 rows), `position_analysis_runs` (0),
`stock_analyses` (0), `news_articles` (0). `scan_results` holds 90 rows of
one-off scans, not a per-position time series.

So there is no stored history of what the indicators or the news said about an
open position on day 2. Price mechanics can be backtested right now against all
374 closed trades because `mfe_inr` / `mae_inr` were recorded on every mark.
The other approaches cannot be measured at all before shipping.

The decision is not "price is better" — it is **"price is the only one we can
prove before it touches live money."**

A second consideration reinforces the order: the host machine is off for much of
market hours, which is why `thesis_reeval` has run 6 times in its life. A
scheduled LLM re-evaluation degrades to zero under downtime; a check inside the
existing 5-minute `mark_to_market` runs whenever anything runs at all.

These are layers, not alternatives. A trail answers *"this position is falling
away from its peak"* — reactive, cheap, always on. A re-evaluation answers
*"the reason I own this has gone"* — predictive, slower, costs tokens per
position. The target architecture has both; only the order is decided here.

## Mechanism

No schema migration is required for the exit logic. `mfe_inr` is already the
high-water mark, updated on every mark by `_update_excursion`, and it is stored
as **P&L in rupees** via `_pnl_inr`, which is already direction-aware. The trail
therefore operates on P&L rather than price and works identically for BUY, SELL
and REVERSE with no direction branching.

```
peak_pct = 100 * mfe_inr / notional_inr      # percent, to match the knobs
keep     = KEEP_PCT / 100                    # fraction, e.g. 60% -> 0.60

Tier 1 — breakeven ratchet:  armed once peak_pct >= BE_ARM_PCT
                             floor = 0                    (exit at entry)

Tier 2 — proportional trail: armed once peak_pct >= ARM_PCT
                             floor = mfe_inr * keep

effective_floor = max(floors of all armed tiers)
exit when current unrealized P&L <= effective_floor
```

`BE_ARM_PCT` and `ARM_PCT` are percentages of notional; `KEEP_PCT` is a
percentage of the peak *gain*. The two are different denominators on purpose —
arming is measured against position size, the trail against how far the position
actually ran.

The tiers compose: at peak +1.0% with KEEP=60% the trail floor is +0.6%, already
above breakeven, so tier 2 becomes the binding constraint once armed. Tier 1
exists solely to cover a trade that runs to just under ARM and then collapses —
today that takes the full stop loss.

### Placement and trigger order

Inside `evaluate_exit` (`src/notifier/ledger.py:300`), which `mark_to_market`
already calls every 5 minutes:

```
1. target hit       -> closed_target   (unchanged, still fires first)
2. stop hit         -> closed_stop     (unchanged — if stop and trail are both
                                        true the stop is lower, so booking it
                                        is the honest outcome)
3. trail/breakeven  -> closed_trail    (NEW)
4. time expired     -> closed_time     (unchanged)
```

The fixed target is unchanged. It is the one bucket already capturing 83%, and
the simulation left it untouched, so none of the projected gain depends on
altering it.

Options get the same two tiers in `evaluate_exit_option`
(`src/options/ledger_helpers.py`), inserted after the stop and before the theta,
expiry-minus-1 and EOD rules.

`closed_trail` is added to `CLOSED_STATUSES` in
`src/analysis/performance_report.py` — it is a rule the strategy follows, so its
outcomes belong in the scorecard.

### Exit price

Booked at `current_price`, the actual mark — **not** at the computed floor. This
is deliberately more conservative than the target/stop convention, which books
at the level. Live results should therefore come in slightly below simulation.

### Parameters

Environment variables, per asset class. Setting any to `0` disables that tier.

| Knob                      | Applies to | Default |
|---------------------------|------------|--------:|
| `TRAIL_BE_ARM_PCT`        | equity     |    0.5% |
| `TRAIL_ARM_PCT`           | equity     |    1.0% |
| `TRAIL_KEEP_PCT`          | equity     |     60% |
| `OPTION_TRAIL_BE_ARM_PCT` | options    |      5% |
| `OPTION_TRAIL_ARM_PCT`    | options    |     10% |
| `OPTION_TRAIL_KEEP_PCT`   | options    |     50% |

Options need a wider arm because premium moves at roughly 80× the underlying's
percentage move — a 1% arm on an option would trigger on noise.

These are round numbers, not the simulated optimum. The parameters were fitted
in-sample on the same 374 trades that motivated the change, so choosing the
peak of the grid would be curve-fitting.

### Guards

Skip the trail entirely when:

- `mfe_inr` is `None` — older trades predate excursion tracking (15 option rows).
- `notional_inr` is `None` or `0` — no denominator for `peak_pct`.
- `mfe_inr <= 0` — the position never went green, so there is no gain to
  protect and the hard stop owns that trade.

## Expected effect

Simulated as a proportional trail with `closed_target` trades left unchanged, so
no projected gain comes from trades that already worked:

| Asset  |   n | baseline | with trail | setting            |
|--------|----:|---------:|-----------:|--------------------|
| Equity | 355 |   −6,529 |    +12,253 | arm 1.0%, keep 60% |
| Option |  19 |  −10,325 |    +21,184 | arm 10%, keep 50%  |

Even the most conservative equity setting tested (arm 2.0%, keep 50%) turns the
equity book positive at +594.

**Deployment impact on the current book:** of 88 open positions, 18 would close
on the first mark, booking **+₹425** combined. No fabricated P&L, because the
exit is taken at the live mark. Those 18 have already given back their gains, so
closing them is correct behaviour applied retroactively.

## Phase-2 recording

A narrow new table, `position_snapshots`, one row per (trade, day):

- **Technicals:** RSI, MACD signal, SMA distance, ATR%, trend — from
  `src/analysis/technical_indicators.py`.
- **News:** count and latest sentiment for the ticker over the trailing 24h.
- **Position state:** unrealized P&L, MFE, MAE, days open.

Not `position_analysis_results` — that table is LLM-shaped (`action`,
`reasoning`, `updated_conviction`), and encoding indicator blobs into
`changes_json` would be a hack.

Written from **inside `mark_to_market`, on the first mark of each day per
trade** — not from a job pinned to a clock time. Uptime is the binding
constraint, and a clock-pinned job is exactly how `thesis_reeval` ended up
running 6 times in its life. OHLC is cached per (ticker, day), mirroring the
existing cache in `src/options/atr.py`: roughly 90 yfinance calls per day, no
LLM cost.

After ~3 weeks this history makes an indicator- or news-confirmed exit
backtestable, at which point phase 2 can be decided on evidence.

## Testing

Test-driven, via `superpowers:test-driven-development`.

Unit coverage:

- Arming thresholds — below, exactly at, and above `BE_ARM` and `ARM`.
- Each tier in isolation, and the two composed (trail floor supersedes breakeven
  once armed).
- Direction-agnosticism — BUY, SELL and REVERSE share one code path because the
  trail works on P&L; assert all three.
- Trigger ordering — target and stop both beat the trail; the trail beats time.
- Option ordering — the trail sits after the stop and before theta, expiry-1
  and EOD.
- All three guards (`mfe_inr` None, `notional_inr` 0, `mfe_inr <= 0`).
- Each kill switch, per tier per asset class.
- `closed_trail` present in `CLOSED_STATUSES`.

Plus a regression test that replays historical MFE/MAE fixtures and asserts the
aggregate improvement, pinning the measured behaviour rather than trusting it.

Any new option test using ≤5 DTE must pin the clock via `_now_ist`, or it will
pass and fail depending on the time of day the suite runs.

## Rollout

1. Ship with the market closed.
2. Kill switches available per tier per asset class; `0` disables.
3. First session: compare `closed_trail` peak versus booked, and confirm the 18
   expected immediate closes land near +₹425.

## Known limitations

- The trail always gives back `KEEP%` of the peak by construction. A news-driven
  exit could leave at the peak; this cannot.
- It cannot distinguish a healthy pullback in an uptrend from a broken thesis.
  It exits both identically — precisely what phase-2 indicator confirmation
  would address.
- On an overnight gap it exits at the gap, no better than today's stop.
- Parameters are fitted in-sample on 374 trades.
- The option simulation rests on 19 trades, only 6 of which carry MFE data.
  Directional, not conclusive.
