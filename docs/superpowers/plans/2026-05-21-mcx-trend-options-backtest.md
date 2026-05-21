# MCX Trend-Following Options Backtest — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a backtest that measures whether a 20/50-day MA-crossover trend signal on MCX gold/crude (via yfinance proxy futures) yields a positive-expectancy *options* strategy after theta and costs, and emits a fixed go/no-go number.

**Architecture:** Six small, single-responsibility modules under `src/backtest/`: a yfinance data adapter, a pure MA-crossover signal, a stdlib Black-Scholes model, a two-stage backtest engine (underlying then option overlay), a metrics summarizer, and a CLI runner. Each is pure/leaf except the engine (composes signal+model+levels) and the runner (composes engine+adapter+metrics). No DB, no scheduler — this is offline analysis.

**Tech Stack:** Python 3.11+, pandas, numpy, yfinance (already deps), `math.erf` for the normal CDF (scipy intentionally avoided — not installed). Reuses `src.options.levels.compute_option_levels` and `src.options.strike_picker.pick_atm_strike` so modeled exits match the live path.

**Note on commits:** every `git commit` below should carry the standard trailer
`Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>`.

**Spec:** `docs/superpowers/specs/2026-05-21-mcx-trend-options-backtest-design.md`

---

## File structure

```
src/backtest/
  __init__.py          # empty package marker
  ma_signal.py         # Signal dataclass + compute_ma_signals(df, fast, slow)
  option_model.py      # bs_price(...), bs_delta(...)   (math.erf, no scipy)
  metrics.py           # summarize(returns) -> dict of trade stats
  data_adapter.py      # PROXY_SYMBOLS + get_proxy_history(symbol, years)
  engine.py            # Stage1Trade/Stage2Trade + run_stage1 / run_stage2
  run_backtest.py      # run(...) CLI: both stages, gate, report artifact
tests/unit/
  test_bt_ma_signal.py
  test_bt_option_model.py
  test_bt_metrics.py
  test_bt_data_adapter.py
  test_bt_engine.py
  test_bt_run_backtest.py
docs/superpowers/specs/artifacts/
  2026-05-21-mcx-trend-backtest-report.md   # written by the runner (Task 7)
```

---

## Task 1: MA-crossover signal

**Files:**
- Create: `src/backtest/__init__.py`
- Create: `src/backtest/ma_signal.py`
- Test: `tests/unit/test_bt_ma_signal.py`

- [ ] **Step 1: Create the empty package marker**

```bash
# src/backtest/__init__.py is intentionally empty
```
Create `src/backtest/__init__.py` containing a single comment line:
```python
"""Offline backtest package — trend-following options validation."""
```

- [ ] **Step 2: Write the failing test**

```python
# tests/unit/test_bt_ma_signal.py
"""Tests for src/backtest/ma_signal.py — MA-crossover signal detection."""
import pandas as pd

from src.backtest.ma_signal import Signal, compute_ma_signals


def _df(prices):
    return pd.DataFrame({"close": prices})


def test_golden_then_death_cross_emits_long_then_short():
    # flat, then a clean ramp up (golden cross), then a clean ramp down (death cross)
    prices = [10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8]
    sigs = compute_ma_signals(_df(prices), fast=2, slow=3)
    assert [s.direction for s in sigs] == ["LONG", "SHORT"]
    assert all(isinstance(s, Signal) for s in sigs)
    assert sigs[0].price > 0


def test_flat_series_emits_no_signals():
    assert compute_ma_signals(_df([10] * 20), fast=2, slow=3) == []


def test_too_short_series_emits_no_signals():
    assert compute_ma_signals(_df([1, 2, 3]), fast=20, slow=50) == []
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_ma_signal.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.ma_signal'`

- [ ] **Step 4: Write the minimal implementation**

```python
# src/backtest/ma_signal.py
"""
MA-crossover trend signal. Pure function of a price DataFrame — no I/O.

A Signal is emitted ONLY on the bar where the fast SMA crosses the slow SMA
(golden cross -> LONG, death cross -> SHORT), not on every bar the relation
holds. Two parameters only (fast, slow) to keep the backtest trustworthy.
"""
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Signal:
    date: object       # df index label (Timestamp or int)
    direction: str     # "LONG" or "SHORT"
    price: float       # close on the signal bar


def compute_ma_signals(df: pd.DataFrame, fast: int = 20, slow: int = 50) -> list[Signal]:
    """Detect fast/slow SMA crossovers; emit one Signal per flip."""
    if df.empty or len(df) < slow + 1:
        return []
    closes = df["close"]
    diff = (closes.rolling(fast).mean() - closes.rolling(slow).mean()).dropna()

    signals: list[Signal] = []
    prev = None
    for ts, d in diff.items():
        if prev is not None:
            if prev <= 0 and d > 0:
                signals.append(Signal(ts, "LONG", float(closes.loc[ts])))
            elif prev >= 0 and d < 0:
                signals.append(Signal(ts, "SHORT", float(closes.loc[ts])))
        prev = d
    return signals
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_ma_signal.py -v`
Expected: PASS (3 passed)

- [ ] **Step 6: Commit**

```bash
git add src/backtest/__init__.py src/backtest/ma_signal.py tests/unit/test_bt_ma_signal.py
git commit -m "feat(backtest): MA-crossover trend signal"
```

---

## Task 2: Black-Scholes option model

**Files:**
- Create: `src/backtest/option_model.py`
- Test: `tests/unit/test_bt_option_model.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_bt_option_model.py
"""Tests for src/backtest/option_model.py — stdlib Black-Scholes."""
from src.backtest.option_model import bs_price, bs_delta


def test_atm_call_matches_textbook():
    # S=K=100, r=0, sigma=0.2, T=1y -> ~7.97
    assert abs(bs_price(100, 100, 1.0, 0.0, 0.2, "CE") - 7.97) < 0.05


def test_atm_put_equals_call_when_rate_zero():
    # put-call parity at r=0, S=K: call == put
    c = bs_price(100, 100, 1.0, 0.0, 0.2, "CE")
    p = bs_price(100, 100, 1.0, 0.0, 0.2, "PE")
    assert abs(c - p) < 0.02


def test_price_is_intrinsic_at_expiry():
    assert bs_price(110, 100, 0.0, 0.05, 0.2, "CE") == 10.0
    assert bs_price(90, 100, 0.0, 0.05, 0.2, "CE") == 0.0
    assert bs_price(90, 100, 0.0, 0.05, 0.2, "PE") == 10.0


def test_theta_decays_atm_value():
    far = bs_price(100, 100, 1.0, 0.05, 0.2, "CE")
    near = bs_price(100, 100, 0.02, 0.05, 0.2, "CE")
    assert near < far


def test_deltas_in_expected_range():
    assert 0.4 < bs_delta(100, 100, 1.0, 0.0, 0.2, "CE") < 0.7
    assert -0.6 < bs_delta(100, 100, 1.0, 0.0, 0.2, "PE") < -0.3
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_option_model.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.option_model'`

- [ ] **Step 3: Write the minimal implementation**

```python
# src/backtest/option_model.py
"""
Black-Scholes price + delta using only the standard library.

Normal CDF via math.erf (scipy is not installed). Options are treated as
European-style for modeling. `kind` is "CE" (call) or "PE" (put). T is in
years. At/after expiry (T<=0) or with sigma<=0 we return intrinsic value.
"""
import math


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _d1(S: float, K: float, T: float, r: float, sigma: float) -> float:
    return (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))


def bs_price(S: float, K: float, T: float, r: float, sigma: float, kind: str) -> float:
    """European Black-Scholes price; intrinsic value when T<=0 or sigma<=0."""
    if T <= 0 or sigma <= 0:
        return max(S - K, 0.0) if kind == "CE" else max(K - S, 0.0)
    d1 = _d1(S, K, T, r, sigma)
    d2 = d1 - sigma * math.sqrt(T)
    if kind == "CE":
        return S * _norm_cdf(d1) - K * math.exp(-r * T) * _norm_cdf(d2)
    return K * math.exp(-r * T) * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def bs_delta(S: float, K: float, T: float, r: float, sigma: float, kind: str) -> float:
    """Option delta; step function at expiry."""
    if T <= 0 or sigma <= 0:
        if kind == "CE":
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0
    d1 = _d1(S, K, T, r, sigma)
    return _norm_cdf(d1) if kind == "CE" else _norm_cdf(d1) - 1.0
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_option_model.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/option_model.py tests/unit/test_bt_option_model.py
git commit -m "feat(backtest): stdlib Black-Scholes price/delta"
```

---

## Task 3: Metrics summarizer

**Files:**
- Create: `src/backtest/metrics.py`
- Test: `tests/unit/test_bt_metrics.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_bt_metrics.py
"""Tests for src/backtest/metrics.py — trade-stats summary."""
from src.backtest.metrics import summarize


def test_basic_stats():
    s = summarize([100, -50, 100, -50])
    assert s["trades"] == 4
    assert s["win_rate"] == 0.5
    assert s["avg_win"] == 100.0
    assert s["avg_loss"] == 50.0
    assert s["expectancy"] == 25.0
    assert s["profit_factor"] == 2.0


def test_max_drawdown_on_equity_curve():
    # equity path: 100, 50, 150, 100 -> peak 150 -> trough-from-peak = -50
    s = summarize([100, -50, 100, -50])
    assert s["max_drawdown"] == -50.0


def test_all_wins_profit_factor_is_inf():
    s = summarize([10, 20, 30])
    assert s["profit_factor"] == float("inf")
    assert s["avg_loss"] == 0.0


def test_empty_is_zeroed():
    s = summarize([])
    assert s["trades"] == 0
    assert s["expectancy"] == 0.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_metrics.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.metrics'`

- [ ] **Step 3: Write the minimal implementation**

```python
# src/backtest/metrics.py
"""Summarize a list of per-trade returns into the stats the gate needs."""


def summarize(returns: list[float]) -> dict:
    """
    returns: per-trade P&L (currency or fractional). Returns dict with
    trades, win_rate, avg_win, avg_loss, expectancy, profit_factor,
    max_drawdown (<=0). Empty input -> all zeros.
    """
    n = len(returns)
    if n == 0:
        return {"trades": 0, "win_rate": 0.0, "avg_win": 0.0, "avg_loss": 0.0,
                "expectancy": 0.0, "profit_factor": 0.0, "max_drawdown": 0.0}

    wins = [r for r in returns if r > 0]
    losses = [r for r in returns if r < 0]
    gross_win = sum(wins)
    gross_loss = -sum(losses)  # positive magnitude

    equity = peak = max_dd = 0.0
    for r in returns:
        equity += r
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)

    return {
        "trades": n,
        "win_rate": len(wins) / n,
        "avg_win": (gross_win / len(wins)) if wins else 0.0,
        "avg_loss": (gross_loss / len(losses)) if losses else 0.0,
        "expectancy": sum(returns) / n,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else float("inf"),
        "max_drawdown": max_dd,
    }
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_metrics.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/metrics.py tests/unit/test_bt_metrics.py
git commit -m "feat(backtest): trade-stats summarizer"
```

---

## Task 4: Proxy-futures data adapter

**Files:**
- Create: `src/backtest/data_adapter.py`
- Test: `tests/unit/test_bt_data_adapter.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_bt_data_adapter.py
"""Tests for src/backtest/data_adapter.py — yfinance proxy history (mocked)."""
import pandas as pd

from src.backtest import data_adapter
from src.backtest.data_adapter import get_proxy_history, PROXY_SYMBOLS


def test_unknown_symbol_returns_empty():
    assert get_proxy_history("MCX_NOPE").empty


def test_known_symbols_mapped():
    assert PROXY_SYMBOLS["MCX_GOLDM"] == "GC=F"
    assert PROXY_SYMBOLS["MCX_CRUDEOILM"] == "CL=F"


def test_normalizes_columns_and_drops_na(monkeypatch):
    fake = pd.DataFrame({
        "Open": [1.0, 2.0], "High": [2.0, 3.0], "Low": [0.5, 1.0],
        "Close": [1.5, 2.5], "Volume": [100, 200],
    })
    monkeypatch.setattr(data_adapter.yf, "download", lambda *a, **k: fake)
    df = get_proxy_history("MCX_GOLDM", years=1)
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 2


def test_empty_download_returns_empty(monkeypatch):
    monkeypatch.setattr(data_adapter.yf, "download", lambda *a, **k: pd.DataFrame())
    assert get_proxy_history("MCX_GOLDM", years=1).empty
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_data_adapter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.data_adapter'`

- [ ] **Step 3: Write the minimal implementation**

```python
# src/backtest/data_adapter.py
"""
Backtest data adapter — daily OHLC for the international proxy future mapped
from an MCX symbol, via yfinance. Proxies (USD COMEX/NYMEX) are used to test
the trend EDGE and theta survival, not exact INR P&L (see spec §7/§11).
"""
import logging

import pandas as pd
import yfinance as yf


logger = logging.getLogger(__name__)

PROXY_SYMBOLS: dict[str, str] = {
    "MCX_GOLDM": "GC=F",      # COMEX gold front-month continuous
    "MCX_CRUDEOILM": "CL=F",  # NYMEX WTI front-month continuous
}


def get_proxy_history(symbol: str, years: int = 15) -> pd.DataFrame:
    """Daily OHLCV for the proxy of `symbol`. Empty DataFrame on any failure."""
    proxy = PROXY_SYMBOLS.get(symbol)
    if proxy is None:
        logger.warning("[backtest] no proxy mapping for %s", symbol)
        return pd.DataFrame()
    try:
        raw = yf.download(proxy, period=f"{years}y", interval="1d",
                          auto_adjust=False, progress=False)
    except Exception as e:
        logger.warning("[backtest] yfinance fetch failed for %s: %s", proxy, e)
        return pd.DataFrame()
    if raw is None or raw.empty:
        return pd.DataFrame()

    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)
    keep = [c for c in ("open", "high", "low", "close", "volume") if c in df.columns]
    return df[keep].dropna()
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_data_adapter.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/data_adapter.py tests/unit/test_bt_data_adapter.py
git commit -m "feat(backtest): yfinance proxy-futures data adapter"
```

---

## Task 5: Engine — Stage 1 (underlying expectancy)

**Files:**
- Create: `src/backtest/engine.py`
- Test: `tests/unit/test_bt_engine.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_bt_engine.py
"""Tests for src/backtest/engine.py."""
import pandas as pd

from src.backtest.engine import run_stage1, Stage1Trade


def _df(prices):
    return pd.DataFrame({"close": prices})


def test_stage1_clean_uptrend_books_long_win():
    # ramp up triggers a LONG; held to the last bar -> positive return
    prices = [10, 10, 10, 12, 14, 16, 18, 20, 22, 24]
    trades = run_stage1(_df(prices), fast=2, slow=3)
    assert len(trades) >= 1
    first = trades[0]
    assert isinstance(first, Stage1Trade)
    assert first.direction == "LONG"
    assert first.return_pct > 0


def test_stage1_short_leg_profits_when_price_falls():
    prices = [10, 10, 10, 12, 14, 16, 18, 20, 18, 16, 14, 12, 10, 8, 6]
    trades = run_stage1(_df(prices), fast=2, slow=3)
    shorts = [t for t in trades if t.direction == "SHORT"]
    assert shorts and shorts[0].return_pct > 0


def test_stage1_no_signals_no_trades():
    assert run_stage1(_df([10] * 10), fast=2, slow=3) == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_engine.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.engine'`

- [ ] **Step 3: Write the minimal implementation**

```python
# src/backtest/engine.py
"""
Backtest engine. Stage 1 walks the MA-cross signal on the underlying to
measure directional expectancy. Stage 2 (Task 6) overlays a modeled option.
"""
from dataclasses import dataclass

import pandas as pd

from src.backtest.ma_signal import compute_ma_signals


@dataclass
class Stage1Trade:
    entry_date: object
    exit_date: object
    direction: str       # "LONG" / "SHORT"
    entry_price: float
    exit_price: float
    return_pct: float    # signed directional return


def run_stage1(df: pd.DataFrame, fast: int = 20, slow: int = 50) -> list[Stage1Trade]:
    """One trade per signal; exit at the next signal (or last bar for the tail)."""
    signals = compute_ma_signals(df, fast, slow)
    closes = df["close"]
    trades: list[Stage1Trade] = []
    for i, sig in enumerate(signals):
        if i + 1 < len(signals):
            exit_price = signals[i + 1].price
            exit_date = signals[i + 1].date
        else:
            exit_price = float(closes.iloc[-1])
            exit_date = df.index[-1]
        if sig.direction == "LONG":
            ret = (exit_price - sig.price) / sig.price
        else:
            ret = (sig.price - exit_price) / sig.price
        trades.append(Stage1Trade(
            sig.date, exit_date, sig.direction, sig.price, exit_price, ret))
    return trades
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_engine.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/engine.py tests/unit/test_bt_engine.py
git commit -m "feat(backtest): engine Stage 1 underlying expectancy"
```

---

## Task 6: Engine — Stage 2 (option overlay)

**Files:**
- Modify: `src/backtest/engine.py` (add constants, `Stage2Trade`, `run_stage2`)
- Test: `tests/unit/test_bt_engine.py` (add Stage 2 cases)

- [ ] **Step 1: Write the failing test (append to test_bt_engine.py)**

```python
# --- append to tests/unit/test_bt_engine.py ---
from src.backtest.engine import run_stage2, Stage2Trade


def test_stage2_strong_uptrend_first_trade_is_profitable_long():
    # steep, sustained uptrend long enough to clear the slow MA warmup
    prices = [100 + i for i in range(60)]              # +1/day
    prices += [160 - 2 * i for i in range(1, 30)]      # then fall
    trades = run_stage2(pd.DataFrame({"close": prices}), "MCX_CRUDEOILM",
                        fast=20, slow=50)
    assert trades, "expected at least one option trade"
    first = trades[0]
    assert isinstance(first, Stage2Trade)
    assert first.direction == "LONG"
    assert first.exit_reason in {"target", "stop", "expiry", "opposite_signal", "window_end"}
    assert first.pnl_pct > 0  # a clean trend should beat theta on this fixture


def test_stage2_no_signals_no_trades():
    flat = pd.DataFrame({"close": [50.0] * 80})
    assert run_stage2(flat, "MCX_GOLDM", fast=20, slow=50) == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_engine.py -k stage2 -v`
Expected: FAIL with `ImportError: cannot import name 'run_stage2'`

- [ ] **Step 3: Add the implementation to `src/backtest/engine.py`**

Add these imports at the top of `engine.py` (below the existing imports):

```python
from src.backtest.option_model import bs_price, bs_delta
from src.options.levels import compute_option_levels, default_atr_pct_for_underlying
from src.options.strike_picker import pick_atm_strike
```

Add these module-level constants (below the imports):

```python
# --- Stage 2 modeling constants (see spec §7) ---
IV_MULT = 1.15        # buyers pay IV > realized vol -> conservative premium
COST_PCT = 0.01       # round-trip brokerage+STT+slippage, % of premium
RISK_FREE = 0.065     # flat INR short rate
VOL_WINDOW = 20       # bars for realized-vol estimate
EXPIRY_BARS = 21      # ~1 trading month to expiry at entry
TRADING_DAYS = 252.0
```

Append `Stage2Trade` and the helpers/`run_stage2`:

```python
import math


@dataclass
class Stage2Trade:
    entry_date: object
    exit_date: object
    direction: str
    entry_premium: float
    exit_premium: float
    pnl_pct: float        # net of COST_PCT
    exit_reason: str


def _realized_vol(closes: pd.Series, end_pos: int, window: int = VOL_WINDOW) -> float:
    seg = closes.iloc[max(0, end_pos - window):end_pos + 1]
    rets = seg.pct_change().dropna()
    if len(rets) < 2:
        return 0.20
    return float(rets.std() * math.sqrt(TRADING_DAYS))


def run_stage2(df: pd.DataFrame, symbol: str, fast: int = 20, slow: int = 50,
               iv_mult: float = IV_MULT, cost_pct: float = COST_PCT) -> list["Stage2Trade"]:
    """
    Overlay a modeled near-ATM monthly option on each MA-cross signal.
    Re-prices daily (theta), exits on stop/target/opposite-signal/expiry, and
    books pnl net of cost. Stop/target come from compute_option_levels so the
    backtest matches the live exit rule.
    """
    signals = compute_ma_signals(df, fast, slow)
    closes = df["close"]
    pos_of = {ts: i for i, ts in enumerate(df.index)}
    atr_pct = default_atr_pct_for_underlying(symbol)
    trades: list[Stage2Trade] = []

    for s_i, sig in enumerate(signals):
        entry_pos = pos_of[sig.date]
        S0 = sig.price
        kind = "CE" if sig.direction == "LONG" else "PE"
        K = float(pick_atm_strike(symbol, S0))
        sigma = _realized_vol(closes, entry_pos) * iv_mult or 0.20 * iv_mult
        T0 = EXPIRY_BARS / TRADING_DAYS

        entry_prem = bs_price(S0, K, T0, RISK_FREE, sigma, kind)
        if entry_prem <= 0:
            continue
        delta = bs_delta(S0, K, T0, RISK_FREE, sigma, kind)
        stop, target = compute_option_levels(entry=entry_prem, delta=delta,
                                              underlying_atr_pct=atr_pct)

        next_sig_pos = pos_of[signals[s_i + 1].date] if s_i + 1 < len(signals) else len(df) - 1
        expiry_pos = entry_pos + EXPIRY_BARS
        last_pos = min(next_sig_pos, expiry_pos, len(df) - 1)

        exit_prem = exit_reason = None
        exit_date = df.index[last_pos]
        for pos in range(entry_pos + 1, last_pos + 1):
            bars_left = max(EXPIRY_BARS - (pos - entry_pos), 0)
            prem = bs_price(float(closes.iloc[pos]), K, bars_left / TRADING_DAYS,
                            RISK_FREE, sigma, kind)
            if prem <= stop:
                exit_prem, exit_reason, exit_date = stop, "stop", df.index[pos]; break
            if prem >= target:
                exit_prem, exit_reason, exit_date = target, "target", df.index[pos]; break
            if pos == expiry_pos:
                exit_prem, exit_reason, exit_date = prem, "expiry", df.index[pos]; break
            if pos == next_sig_pos:
                exit_prem, exit_reason, exit_date = prem, "opposite_signal", df.index[pos]; break

        if exit_prem is None:
            bars_left = max(EXPIRY_BARS - (last_pos - entry_pos), 0)
            exit_prem = bs_price(float(closes.iloc[last_pos]), K, bars_left / TRADING_DAYS,
                                 RISK_FREE, sigma, kind)
            exit_reason = "window_end"

        pnl_pct = (exit_prem - entry_prem) / entry_prem - cost_pct
        trades.append(Stage2Trade(sig.date, exit_date, sig.direction,
                                   entry_prem, exit_prem, pnl_pct, exit_reason))
    return trades
```

> Note: move `import math` to the top of the file with the other stdlib imports rather than mid-file; shown here only to flag the dependency.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_engine.py -v`
Expected: PASS (all Stage 1 + Stage 2 cases)

- [ ] **Step 5: Commit**

```bash
git add src/backtest/engine.py tests/unit/test_bt_engine.py
git commit -m "feat(backtest): engine Stage 2 modeled-option overlay"
```

---

## Task 7: Runner — gate + report, then run it for real

**Files:**
- Create: `src/backtest/run_backtest.py`
- Test: `tests/unit/test_bt_run_backtest.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_bt_run_backtest.py
"""Tests for src/backtest/run_backtest.py — orchestration + gate (mocked data)."""
import pandas as pd

from src.backtest import run_backtest


def _trending_df():
    prices = [100 + i for i in range(60)] + [160 - 2 * i for i in range(1, 60)]
    idx = pd.date_range("2020-01-01", periods=len(prices), freq="D")
    return pd.DataFrame({"close": prices}, index=idx)


def test_run_returns_result_dict_and_writes_report(tmp_path, monkeypatch):
    monkeypatch.setattr(run_backtest, "get_proxy_history",
                        lambda symbol, years=15: _trending_df())
    out = tmp_path / "report.md"
    result = run_backtest.run(years=1, report_path=str(out))
    assert set(result.keys()) >= {"stage1", "stage2", "passed"}
    assert isinstance(result["passed"], bool)
    assert out.exists()
    assert "Stage 1" in out.read_text()


def test_no_data_marks_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(run_backtest, "get_proxy_history",
                        lambda symbol, years=15: pd.DataFrame())
    result = run_backtest.run(years=1, report_path=str(tmp_path / "r.md"))
    assert result["passed"] is False
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_bt_run_backtest.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.backtest.run_backtest'`

- [ ] **Step 3: Write the minimal implementation**

```python
# src/backtest/run_backtest.py
"""
Backtest runner: fetch proxy history, run Stage 1, gate, run Stage 2, gate,
write a human-readable report. The go/no-go thresholds are fixed in advance
(spec §8) so results can't be rationalized after the fact.
"""
import logging
from pathlib import Path

from src.backtest.data_adapter import get_proxy_history, PROXY_SYMBOLS
from src.backtest.engine import run_stage1, run_stage2
from src.backtest.metrics import summarize


logger = logging.getLogger(__name__)

SYMBOLS = list(PROXY_SYMBOLS.keys())
STAGE1_MIN_TRADES = 30
STAGE2_MIN_TRADES = 30
STAGE2_PF_GATE = 1.3
DEFAULT_REPORT = "docs/superpowers/specs/artifacts/2026-05-21-mcx-trend-backtest-report.md"


def run(years: int = 15, fast: int = 20, slow: int = 50,
        report_path: str = DEFAULT_REPORT) -> dict:
    lines: list[str] = ["# MCX Trend-Following Options — Backtest Report", ""]
    pooled_s1: list[float] = []
    frames: dict = {}

    for sym in SYMBOLS:
        df = get_proxy_history(sym, years=years)
        if df.empty:
            lines.append(f"- {sym}: **NO DATA**")
            continue
        s1 = summarize([t.return_pct for t in run_stage1(df, fast, slow)])
        pooled_s1 += [t.return_pct for t in run_stage1(df, fast, slow)]
        frames[sym] = df
        lines.append(f"- {sym} Stage 1: {s1}")

    s1_pooled = summarize(pooled_s1)
    lines += ["", f"## Pooled Stage 1\n{s1_pooled}", ""]

    s2_pooled = summarize([])
    passed = False
    if s1_pooled["trades"] < STAGE1_MIN_TRADES or s1_pooled["expectancy"] < 0:
        lines.append("**STAGE 1 GATE FAILED** — trend signal lacks directional edge; stop.")
    else:
        pooled_s2: list[float] = []
        for sym, df in frames.items():
            t2 = run_stage2(df, sym, fast, slow)
            pooled_s2 += [t.pnl_pct for t in t2]
            lines.append(f"- {sym} Stage 2: {summarize([t.pnl_pct for t in t2])}")
        s2_pooled = summarize(pooled_s2)
        lines += ["", f"## Pooled Stage 2\n{s2_pooled}", ""]
        passed = (s2_pooled["trades"] >= STAGE2_MIN_TRADES
                  and s2_pooled["expectancy"] > 0
                  and s2_pooled["profit_factor"] > STAGE2_PF_GATE)
        lines.append(
            f"**STAGE 2 GATE {'PASSED' if passed else 'FAILED'}** "
            f"(need expectancy>0, profit_factor>{STAGE2_PF_GATE}, trades>={STAGE2_MIN_TRADES})")

    text = "\n".join(lines)
    out = Path(report_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    return {"stage1": s1_pooled, "stage2": s2_pooled, "passed": passed}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
```

> DRY cleanup while implementing: the loop above calls `run_stage1` twice for `pooled_s1` — compute it once into a local and reuse. Fix that as you write it (the test only checks the result/report, so keep it single-call).

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_bt_run_backtest.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Run the FULL backtest suite**

Run: `python -m pytest tests/unit/test_bt_*.py -v`
Expected: PASS (all backtest tests)

- [ ] **Step 6: Commit**

```bash
git add src/backtest/run_backtest.py tests/unit/test_bt_run_backtest.py
git commit -m "feat(backtest): runner with fixed go/no-go gate + report"
```

- [ ] **Step 7: Run the backtest for real (needs internet for yfinance)**

Run: `python -m src.backtest.run_backtest`
Expected: prints the report and writes `docs/superpowers/specs/artifacts/2026-05-21-mcx-trend-backtest-report.md`.
**This is the deliverable** — read the Pooled Stage 2 line and the gate verdict. That number decides whether we proceed to Phase 3 (live wiring) or conclude trend-following on MCX options doesn't pay its theta.

- [ ] **Step 8: Commit the report artifact**

```bash
git add docs/superpowers/specs/artifacts/2026-05-21-mcx-trend-backtest-report.md
git commit -m "chore(backtest): record MCX trend backtest report"
```

---

## Self-review notes (already applied)

- **Spec coverage:** §4 strategy → Tasks 1,5,6; §5 components → Tasks 1–7 (one per module); §7 modeling assumptions → Task 6 constants; §8 gate → Task 7; §10 testing → tests in every task. Phase 3 (§9) intentionally NOT implemented (gated).
- **Type consistency:** `Signal(date,direction,price)`, `Stage1Trade(...return_pct)`, `Stage2Trade(...pnl_pct,exit_reason)`, `summarize(...)->dict` keys are referenced identically across Tasks 5–7.
- **Known approximations (acceptable for v1, noted in spec §11):** proxy USD prices with MCX strike intervals (moneyness stays ~ATM); `EXPIRY_BARS` counts trading bars not calendar days; realized-vol proxy for IV with a conservative ×1.15 bump.
```
