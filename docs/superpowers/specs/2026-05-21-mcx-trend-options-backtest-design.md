# MCX Trend-Following Options — Backtest (v1)

- **Date:** 2026-05-21
- **Status:** Design approved; spec under review
- **Author:** brainstormed with Claude
- **Topic slug:** mcx-trend-options-backtest

## 1. Context & motivation

The paper-trading brain currently emits commodity options from an **LLM
conviction** signal (`commodity_option_emit_job`) and from **non-directional
monthly straddles** (`commodity_proactive_job`), and it **always buys** the
option. Session analysis showed the LLM conviction signal is anti-predictive
(higher conviction lost *more*), and buying naked options pays theta every day.
Net result: the options book is the single largest source of paper losses.

Trend-following (time-series momentum) is the best-supported *systematic* edge
in commodities — it follows measurable price trend rather than predicting news,
so it does not depend on the LLM at all. This spec replaces the question "can
the LLM predict commodity direction?" with "does a simple trend rule have an
edge on MCX commodities, and does that edge survive option theta?" — and it
answers that with a **backtest before risking any (paper) capital**.

## 2. Goal & non-goals

**Goal:** Determine, with a backtest, whether a 20/50-day moving-average
crossover trend signal on MCX gold and crude produces a *positive-expectancy*
options strategy after theta and costs — and produce a fixed go/no-go number
that decides whether we wire it live.

**Non-goals (explicitly out of scope for this spec):**
- Live wiring / scheduler changes (Phase 3 — contingent on the backtest result).
- Index options (NIFTY/BankNIFTY) and SENSEX.
- Defined-risk option structures (spreads). v1 is naked long CE/PE only.
- Parameter optimization sweeps beyond a tiny sanity grid (overfitting risk).
- Carry/roll-yield or seasonality signals.

## 3. Scope

This spec delivers **Phases 1–2 (the backtest) only**. Phase 3 (live emission)
is described in §9 but is **gated**: we do not implement it unless the backtest
clears the decision rule in §8.

## 4. Strategy definition (v1)

- **Universe:** MCX_GOLDM, MCX_CRUDEOILM (the two minis already wired in
  `COMMODITY_SPECS`, `src/options/commodity_job.py`).
- **Signal:** simple-MA crossover on the daily series.
  - Defaults: **fast = 20**, **slow = 50**.
  - **Long** when fast crosses *above* slow (golden cross) → buy near-ATM CE.
  - **Short** when fast crosses *below* slow (death cross) → buy near-ATM PE.
  - Only two parameters, deliberately, to keep the backtest trustworthy.
- **Entry:** on the bar that confirms a fresh cross, open one near-ATM
  **monthly** option in the trend direction. **One open position per
  commodity** at a time — no pyramiding, no averaging.
- **Exit:** whichever occurs first —
  1. opposite cross (trend flips),
  2. option **stop** hit,
  3. option **target** hit,
  4. **expiry** (roll into the next monthly if the signal still holds).
- **Stops/targets:** computed by the *same* `compute_option_levels(...)` the
  live path uses (`src/options/levels.py`), so the backtest reflects real
  live exit behavior rather than an idealized rule.

## 5. Architecture & components

Each component is an isolated unit with a narrow interface and its own tests.

```
src/backtest/
  data_adapter.py     # proxy-futures daily history (yfinance) -> OHLC DataFrame
  ma_signal.py        # MA-cross signal: DataFrame -> list[Signal]
  option_model.py     # Black-Scholes price/greeks for the option overlay
  engine.py           # Stage-1 (underlying) + Stage-2 (option) backtest loops
  metrics.py          # trade stats -> report dict
  run_backtest.py     # CLI entry: runs both stages, prints/writes the report
tests/unit/
  test_bt_ma_signal.py
  test_bt_option_model.py
  test_bt_engine.py
  test_bt_metrics.py
```

**`data_adapter.py`** — `get_proxy_history(symbol, years) -> DataFrame`.
Maps `MCX_GOLDM -> "GC=F"`, `MCX_CRUDEOILM -> "CL=F"` (configurable;
`BZ=F` available as a Brent alternative for crude). Returns a clean daily
OHLC DataFrame (date-indexed, ascending) over the requested span. **Default
span ~15y** — GC=F and CL=F both have ~20+ years of daily history on yfinance,
and a 20/50 cross only flips a handful of times per year, so a long window is
required to clear the ≥30-trade minimum in §8.
yfinance is already a project dependency (`src/brain/universe.py`). On fetch
failure returns an empty DataFrame; the engine treats that commodity as
"no data" and reports it rather than crashing.

**`ma_signal.py`** — `compute_ma_signals(df, fast, slow) -> list[Signal]`.
A `Signal` is `(date, direction in {LONG, SHORT}, price)` emitted *only on the
bar where the cross flips*, not every bar the relation holds. Pure function of
the DataFrame; no I/O.

**`option_model.py`** — `bs_price(S, K, T, r, sigma, kind) -> float` plus
`bs_delta(...)`. Standard Black-Scholes (options treated as European-style
for modeling purposes here). Used to (a) price
the entry premium and (b) re-price the option each day to model theta decay and
mark exits. `sigma` is an IV estimate (see §7) — **bumped above realized vol**
so we don't flatter the cost of buying premium.

**`engine.py`** — two entry points:
- `run_stage1(df, fast, slow) -> list[Trade]`: walk the signal on the
  *underlying*; each trade is (entry, exit, direction, underlying P&L %). Tests
  whether the trend rule predicts direction at all. **No option modeling.**
- `run_stage2(df, fast, slow, iv_cfg, cost_cfg) -> list[OptionTrade]`: same
  signal, but each trade buys a modeled near-ATM monthly option, re-prices it
  daily via `option_model`, applies `compute_option_levels`-derived stop/target
  and the expiry-roll rule, and books the option P&L net of modeled costs.

**`metrics.py`** — `summarize(trades) -> dict`: count, win rate, avg win, avg
loss, expectancy/trade, profit factor, max drawdown (on the equity curve of
sequential trades). Computed per-commodity and pooled.

**`run_backtest.py`** — CLI: fetch data → Stage 1 → if Stage-1 pooled
expectancy ≥ 0, Stage 2 → print a readable report and write it to
`docs/superpowers/specs/artifacts/2026-05-21-mcx-trend-backtest-report.md`.

## 6. Data flow

```
yfinance (GC=F, CL=F)
   -> data_adapter.get_proxy_history
   -> ma_signal.compute_ma_signals  (20/50 cross)
   -> engine.run_stage1             (underlying expectancy)
        |- if >= 0 ->
   -> engine.run_stage2             (option overlay: option_model + levels + costs)
   -> metrics.summarize             (per-commodity + pooled)
   -> run_backtest report           (printed + written artifact)
   -> human reads the go/no-go number (§8)
```

## 7. Modeling assumptions (made explicit so the backtest stays honest)

- **IV estimate:** entry premium and daily marks use `sigma = realized_vol *
  IV_MULT` with `IV_MULT = 1.15` (default), because implied vol that option
  *buyers* pay is systematically above realized vol. This makes Stage 2
  *conservative* (buying looks more expensive, as in reality). `IV_MULT` and the
  realized-vol window are config constants, not fit parameters.
- **Risk-free rate `r`:** flat 0.065 (≈ INR short rate); low sensitivity.
- **Transaction costs:** a per-trade round-trip cost (brokerage + STT + slippage)
  modeled as a flat % of premium notional (`COST_PCT`, default 1.0%) and
  subtracted from every trade. Prevents over-optimism on a churny signal.
- **Strike:** near-ATM, rounded to the commodity's strike interval
  (GOLDM 100, CRUDEOILM 10) — matching `pick_atm_strike`.
- **Expiry:** nearest monthly with > 7 days to expiry at entry; roll on expiry.
- **Basis caveat:** proxy futures are USD COMEX/NYMEX, not INR MCX. They are
  used to test the *trend edge and theta survival*, not exact rupee P&L. A
  positive result justifies confirming on MCX-native data in Phase 3; it does
  not promise identical live numbers.

## 8. Go/no-go decision gate (fixed in advance)

We commit to these thresholds *before* seeing results, to avoid rationalizing:

- **Stage 1 gate:** pooled underlying expectancy ≥ 0 over ≥ 30 trades.
  If it fails → **stop**; the trend signal has no directional edge and no option
  wrapper can fix that.
- **Stage 2 gate (the real one):** pooled option expectancy **> 0** AND
  **profit factor > 1.3** over ≥ 30 option trades, after IV bump and costs.
  - **Pass** → proceed to write a Phase 3 (live wiring) spec.
  - **Fail** → conclusion is "trend-following on MCX *options* doesn't pay for
    its theta." That is a valid, money-saving result; we stop or revisit
    structure (e.g., the spreads path we deferred).

## 9. Phase 3 — live wiring (contingent; NOT built in this spec)

Only if §8 passes. Sketch for continuity:
- New `commodity_trend_emit_job` runs daily after MCX close, computes the cross
  on fresh history, and emits a directional option through the existing
  `open_option_trade` / `compute_option_levels` / `can_open` path.
- It **replaces** `commodity_option_emit_job` (LLM-conviction) and
  `commodity_proactive_job` (monthly straddles), which are disabled.
- LLM/news becomes optional context only (e.g., a veto filter), never the trigger.

## 10. Testing strategy (TDD)

Red-green for every unit, on synthetic fixtures with known answers:
- **`ma_signal`:** a hand-built up-then-down series emits exactly one LONG then
  one SHORT signal on the correct bars; a flat/choppy series emits none.
- **`option_model`:** BS price matches textbook values at known inputs; price
  decays toward intrinsic as `T -> 0` (theta sanity); delta in [0,1] for calls.
- **`engine`:** on a fixture with a known clean trend, Stage 1 books the
  expected directional win; Stage 2 books a smaller win after theta/costs;
  expiry-roll and stop/target exits each fire on a fixture designed to trigger
  them.
- **`metrics`:** expectancy, profit factor, and max drawdown match
  hand-computed values on a tiny fixed trade list.

## 11. Risks & limitations

- **Proxy basis** (USD futures vs INR MCX) — addressed in §7; Phase 3 confirms
  on native data.
- **IV assumption** — mitigated by the conservative `IV_MULT` bump; the result
  is a *floor-ish* estimate, not exact.
- **Overfitting** — mitigated by only two parameters and a tiny (if any) sanity
  grid; the decision gate is fixed in advance.
- **Small sample** — only two commodities; the ≥30-trade minimums guard against
  reading noise. A pass is "promising," not "proven for production."
- **Survivorship/continuity** of yfinance front-month series — front-month
  continuous proxies have minor roll artifacts; acceptable for a trend-edge test.

## 12. Open questions / future work

- If Stage 2 passes marginally, the natural next step is the **regime-filtered**
  variant (200-day filter + faster trigger) deferred during brainstorming.
- The **spreads / sell-premium** path (defined-risk, vol-risk-premium) remains
  the structurally sounder long-term direction and is intentionally deferred.
