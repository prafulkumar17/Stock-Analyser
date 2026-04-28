# Commodity Options (Phase 4b-iii) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add MCX commodity-option support (Goldm + Crudeoilm) to the existing options pipeline so high-conviction commodity BrainCalls open paper positions and a monthly proactive straddle on each commodity opens automatically on the first Monday of each month.

**Architecture:** One new module `src/options/commodity_job.py` with two job functions (translation + proactive). Extends the existing `chain_fetcher._INSTRUMENT_KEY` map and the `strike_picker.pick_atm_strike` / `pick_expiry` helpers to handle MCX symbols. Reuses every other piece of the options pipeline unchanged — `asset_class='option'`, `open_option_trade`, MTM dispatcher, email templates, ledger writer.

**Tech Stack:** Python 3.11+, SQLAlchemy, APScheduler, pytest + respx. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-04-28-commodity-options-design.md`

---

## File Structure

**New files:**
- `src/options/commodity_job.py` — translation + proactive jobs for commodities (~250 LOC)
- `tests/unit/test_commodity_job.py` — unit tests for both jobs (~400 LOC)
- `tests/integration/test_phase4biii_e2e.py` — full pipeline e2e (~150 LOC)

**Modified files:**
- `src/options/strike_picker.py` — `pick_atm_strike` becomes table-lookup; `pick_expiry` adds MCX-monthly branch
- `src/options/chain_fetcher.py` — `_INSTRUMENT_KEY` gains 2 new entries
- `src/scheduler/scheduler.py` — register `commodity_emit` + `commodity_proactive`; docstring 10→12 jobs
- `tests/unit/test_strike_picker.py` — add 5 commodity-specific cases
- `tests/unit/test_chain_fetcher.py` — add 2 commodity-resolution cases
- `docs/setup-upstox.md` — add MCX-segment-enable line

**Files NOT touched:**
- `src/options/translation_job.py`, `src/options/proactive_job.py` — index-only, untouched
- `src/notifier/jobs.py` — MTM dispatcher already routes any `asset_class='option'` through `chain_fetcher.get_option_premium`; works automatically once `_INSTRUMENT_KEY` knows the commodity
- `src/notifier/email_templates.py`, `src/notifier/ledger_writer.py` — render any option trade row-by-row, no special casing
- Brain side — already emits `MCX_*` BrainCalls

---

## Task 1: Extend `pick_atm_strike` to be table-driven (foundation)

**Files:**
- Modify: `src/options/strike_picker.py`
- Modify: `tests/unit/test_strike_picker.py`

- [ ] **Step 1: Add the failing tests for commodity intervals**

Append to `tests/unit/test_strike_picker.py` (in the existing `pick_atm_strike` parametrize block — add 4 new cases):

Replace the existing parametrize block at lines 13-21 with:

```python
@pytest.mark.parametrize("underlying, spot, expected", [
    ("NIFTY",         23042.50, 23050),    # rounds up (closer to 23050)
    ("NIFTY",         23024.99, 23000),    # rounds down
    ("NIFTY",         23025.00, 23000),    # banker's rounding (exactly halfway → even)
    ("NIFTY",         23025.01, 23050),    # just over halfway → up
    ("BANKNIFTY",     49520.0,  49500),    # rounds down
    ("BANKNIFTY",     49570.0,  49600),    # rounds up
    ("BANKNIFTY",     49550.0,  49600),    # banker's rounding
    ("MCX_GOLDM",     65043.0,  65000),    # ₹100 interval, rounds down
    ("MCX_GOLDM",     65071.0,  65100),    # ₹100 interval, rounds up
    ("MCX_CRUDEOILM", 6543.0,   6540),     # ₹10 interval
    ("MCX_CRUDEOILM", 6546.0,   6550),     # ₹10 interval, rounds up
])
def test_pick_atm_strike(underlying, spot, expected):
    assert pick_atm_strike(underlying, spot) == expected
```

- [ ] **Step 2: Run, confirm 4 new failures**

```bash
pytest tests/unit/test_strike_picker.py::test_pick_atm_strike -v
```

Expected: 4 failures (`MCX_GOLDM` and `MCX_CRUDEOILM` cases fail because the if/else only knows NIFTY/BANKNIFTY).

- [ ] **Step 3: Refactor `pick_atm_strike` to be table-driven**

Replace lines 16-25 of `src/options/strike_picker.py` with:

```python
NIFTY_STRIKE_INTERVAL = 50
BANKNIFTY_STRIKE_INTERVAL = 100
MCX_GOLDM_STRIKE_INTERVAL = 100
MCX_CRUDEOILM_STRIKE_INTERVAL = 10

_STRIKE_INTERVALS: dict[str, int] = {
    "NIFTY":          NIFTY_STRIKE_INTERVAL,
    "BANKNIFTY":      BANKNIFTY_STRIKE_INTERVAL,
    "MCX_GOLDM":      MCX_GOLDM_STRIKE_INTERVAL,
    "MCX_CRUDEOILM":  MCX_CRUDEOILM_STRIKE_INTERVAL,
}


def pick_atm_strike(underlying: str, spot: float) -> int:
    """Round spot to the nearest valid strike for this underlying."""
    interval = _STRIKE_INTERVALS.get(underlying, NIFTY_STRIKE_INTERVAL)
    # Banker's rounding (Python's default round)
    return int(round(spot / interval) * interval)
```

- [ ] **Step 4: Run, confirm all 11 cases pass**

```bash
pytest tests/unit/test_strike_picker.py::test_pick_atm_strike -v
```

Expected: 11 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/strike_picker.py tests/unit/test_strike_picker.py
git commit -m "feat(options): pick_atm_strike supports MCX commodity intervals"
```

---

## Task 2: Extend `pick_expiry` for MCX commodity-monthly cadence

**Files:**
- Modify: `src/options/strike_picker.py`
- Modify: `tests/unit/test_strike_picker.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_strike_picker.py`:

```python
def test_pick_expiry_commodity_skips_weekly_bias_at_short_horizon():
    """
    Demonstrates the divergence between equity short-horizon weekly bias and
    commodity 'always earliest >= target' logic.

    With available = [May 7, May 28] and horizon=4:
      - Equity (NIFTY) short-horizon (≤5) branch picks May 7 — earliest
        strictly after today.
      - Commodity (MCX_GOLDM) computes target = today+4 = May 8 → skips May 7
        (because May 7 < May 8) → picks May 28.

    Before the new branch is added, MCX_GOLDM would fall into the equity
    short-horizon code and incorrectly pick May 7 — this test catches that.
    """
    today = date(2026, 5, 4)
    available = [date(2026, 5, 7), date(2026, 5, 28)]

    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        equity_exp = pick_expiry("NIFTY", time_horizon_days=4, today=today)
        commodity_exp = pick_expiry("MCX_GOLDM", time_horizon_days=4, today=today)

    assert equity_exp == date(2026, 5, 7)        # equity weekly bias
    assert commodity_exp == date(2026, 5, 28)    # commodity skips weekly


def test_pick_expiry_commodity_long_horizon_picks_earliest_monthly():
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 5),
        date(2026, 6, 5),
        date(2026, 7, 7),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("MCX_CRUDEOILM", time_horizon_days=20, today=today)
    # earliest expiry >= today + 20 = May 24 → June 5
    assert exp == date(2026, 6, 5)


def test_pick_expiry_commodity_horizon_exceeds_returns_longest():
    today = date(2026, 5, 4)
    available = [date(2026, 5, 5), date(2026, 6, 5)]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("MCX_GOLDM", time_horizon_days=180, today=today)
    assert exp == date(2026, 6, 5)
```

- [ ] **Step 2: Run, confirm at least one test fails before the change**

```bash
pytest tests/unit/test_strike_picker.py::test_pick_expiry_commodity_skips_weekly_bias_at_short_horizon tests/unit/test_strike_picker.py::test_pick_expiry_commodity_long_horizon_picks_earliest_monthly tests/unit/test_strike_picker.py::test_pick_expiry_commodity_horizon_exceeds_returns_longest -v
```

Expected: `test_pick_expiry_commodity_skips_weekly_bias_at_short_horizon` FAILS — without the new MCX branch, `MCX_GOLDM` falls into the equity short-horizon code and returns May 7 instead of May 28. The other two tests happen to pass with the current code (their assertions match what the equity long-horizon branch would pick), but they exercise the new code path once it lands and serve as regression coverage.

- [ ] **Step 3: Add the commodity-specific branch**

Replace lines 40-69 of `src/options/strike_picker.py` (the `pick_expiry` function) with:

```python
def pick_expiry(
    underlying: str, time_horizon_days: int, today: date,
) -> Optional[date]:
    """
    Select an expiry appropriate for the given horizon.

    For MCX commodity options (underlying.startswith("MCX_")):
        Always picks the earliest expiry >= today + horizon. Commodity options
        are monthly only — there's no weekly cadence to bias toward.

    For NSE index options:
        Short horizon (≤5 days): earliest expiry strictly after today
        (nearest weekly expiry is sufficient for a short-dated trade).
        Longer horizon (>5 days): earliest expiry >= today + time_horizon_days.

    Falls back to the longest available when the horizon exceeds all expiries.
    Returns None if no expiries are available.
    """
    available = get_available_expiries(underlying)
    if not available:
        return None

    if underlying.startswith("MCX_"):
        # Commodity options: monthly only, no short-horizon weekly bias
        target = today + timedelta(days=time_horizon_days)
        for exp in available:
            if exp >= target:
                return exp
        return available[-1]

    # NSE index options: weekly + monthly cadence
    if time_horizon_days <= _SHORT_HORIZON_DAYS:
        # Nearest future expiry (weekly)
        for exp in available:
            if exp > today:
                return exp
        return available[-1]

    target = today + timedelta(days=time_horizon_days)
    for exp in available:
        if exp >= target:
            return exp
    return available[-1]
```

- [ ] **Step 4: Run all strike_picker tests**

```bash
pytest tests/unit/test_strike_picker.py -v
```

Expected: 14 passed (11 existing + 3 new). No regressions.

- [ ] **Step 5: Commit**

```bash
git add src/options/strike_picker.py tests/unit/test_strike_picker.py
git commit -m "feat(options): pick_expiry uses commodity-monthly branch for MCX_*"
```

---

## Task 3: Extend `chain_fetcher._INSTRUMENT_KEY` with MCX commodities

**Files:**
- Modify: `src/options/chain_fetcher.py`
- Modify: `tests/unit/test_chain_fetcher.py`

**Important note on Upstox MCX instrument keys:** The exact strings (`MCX_FO|Goldm` vs `MCX_FO|GOLDM` vs other casing) are not yet verified against a live Upstox response. The implementer should verify with one live call before committing — see Step 0 below.

- [ ] **Step 0 (one-off live verification, NOT part of the commit):**

Before editing code, run a quick probe to confirm Upstox's canonical instrument-key strings (requires a populated `UPSTOX_ACCESS_TOKEN` in `.env`):

```bash
python -c "
from src.broker.upstox_client import get_chain_for_expiry
from datetime import date
import calendar
# Try the two most likely casings; pick whichever returns non-empty
for key in ['MCX_FO|Goldm', 'MCX_FO|GOLDM', 'MCX_FO|gold-m']:
    print(f'Trying {key}')
    # Use a near-future date — adjust if needed
    r = get_chain_for_expiry(key, date(2026, 5, 5))
    print(f'  → {None if r is None else len(r.get(\"data\", []))} rows')
"
```

If none return results, **STOP and escalate** with status NEEDS_CONTEXT. This means either MCX is not enabled on the user's Upstox app or the instrument-key format differs from spec. Do not guess.

If a key returns rows, use that exact string in Step 3 below. If the user hasn't populated Upstox yet, write the code with the spec's best-guess `MCX_FO|Goldm` / `MCX_FO|Crudeoilm` and note as a concern in your final report — the user will catch any mismatch during their post-implementation smoke test.

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_chain_fetcher.py` (after the existing `test_unknown_underlying_returns_none`):

```python
def test_get_underlying_spot_mcx_goldm():
    fixture = {
        "status": "success",
        "data": {"MCX_FO:Goldm": {"last_price": 65043.0}},
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("MCX_GOLDM")
    assert spot == 65043.0


def test_get_underlying_spot_mcx_crudeoilm():
    fixture = {
        "status": "success",
        "data": {"MCX_FO:Crudeoilm": {"last_price": 6543.0}},
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("MCX_CRUDEOILM")
    assert spot == 6543.0


def test_unknown_mcx_commodity_returns_none():
    """MCX_SILVER is not in _INSTRUMENT_KEY → None without HTTP."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        # No mock route → any HTTP call would raise
        spot = get_underlying_spot("MCX_SILVER")
        expiries = get_available_expiries("MCX_SILVER")
        premium = get_option_premium("MCX_SILVER", 100, date(2026, 5, 5), "CE")
    assert spot is None
    assert expiries == []
    assert premium is None
```

- [ ] **Step 2: Run, confirm 2 failures and 1 pass**

```bash
pytest tests/unit/test_chain_fetcher.py::test_get_underlying_spot_mcx_goldm tests/unit/test_chain_fetcher.py::test_get_underlying_spot_mcx_crudeoilm tests/unit/test_chain_fetcher.py::test_unknown_mcx_commodity_returns_none -v
```

Expected: 2 failures (MCX_GOLDM and MCX_CRUDEOILM not in `_INSTRUMENT_KEY`), 1 pass (`test_unknown_mcx_commodity_returns_none` passes because MCX_SILVER returns None via the existing `_INSTRUMENT_KEY.get(...)` early-return path).

- [ ] **Step 3: Extend `_INSTRUMENT_KEY`**

Edit `src/options/chain_fetcher.py`. Find the `_INSTRUMENT_KEY` dict and add two entries:

Replace:

```python
_INSTRUMENT_KEY = {
    "NIFTY":     "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
}
```

With:

```python
_INSTRUMENT_KEY = {
    "NIFTY":         "NSE_INDEX|Nifty 50",
    "BANKNIFTY":     "NSE_INDEX|Nifty Bank",
    "MCX_GOLDM":     "MCX_FO|Goldm",
    "MCX_CRUDEOILM": "MCX_FO|Crudeoilm",
}
```

(If Step 0's live probe found different canonical strings, use those instead. Document the choice in the commit message.)

- [ ] **Step 4: Run, confirm all 3 new tests pass**

```bash
pytest tests/unit/test_chain_fetcher.py -v
```

Expected: 18 passed (15 existing + 3 new).

- [ ] **Step 5: Commit**

```bash
git add src/options/chain_fetcher.py tests/unit/test_chain_fetcher.py
git commit -m "feat(options): chain_fetcher._INSTRUMENT_KEY supports MCX_GOLDM + MCX_CRUDEOILM"
```

---

## Task 4: `commodity_option_emit_job` — translate commodity calls to options

**Files:**
- Create: `src/options/commodity_job.py`
- Create: `tests/unit/test_commodity_job.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_commodity_job.py`:

```python
"""Tests for the MCX commodity option emit job."""
import time
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.database import (
    Base, BrainCall, PaperTrade, SchedulerJobRun,
)


@pytest.fixture
def in_memory_db():
    """In-memory SQLite shared across one test run."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    class _NoCloseSession:
        def __init__(self, real): self._real = real
        def __getattr__(self, name): return getattr(self._real, name)
        def close(self): pass  # Don't actually close — the test owns the session

    yield _NoCloseSession(session)
    session.close()
    engine.dispose()


def _seed_commodity_call(db, ticker="MCX_GOLD", direction="BUY",
                         conviction=0.85, time_horizon_days=5,
                         tier_depth=1, tier_conflict="Confirmed",
                         timestamp=None):
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"seed-{uuid4().hex}",
        ticker=ticker,
        direction=direction,
        entry_price="market",
        entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=time_horizon_days,
        reasoning="seeded test call",
        tier_depth=tier_depth,
        tier_conflict=tier_conflict,
        conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="brain",
        timestamp=timestamp or datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",  # source call is equity-class even for commodity tickers
    )
    db.add(bc)
    db.commit()
    return bc


def test_commodity_specs_lookup():
    from src.options.commodity_job import COMMODITY_SPECS
    assert COMMODITY_SPECS["MCX_GOLD"]["upstox_underlying"] == "MCX_GOLDM"
    assert COMMODITY_SPECS["MCX_GOLD"]["lot_size"] == 100
    assert COMMODITY_SPECS["MCX_GOLD"]["strike_interval"] == 100
    assert COMMODITY_SPECS["MCX_CRUDE"]["upstox_underlying"] == "MCX_CRUDEOILM"
    assert COMMODITY_SPECS["MCX_CRUDE"]["lot_size"] == 10
    assert COMMODITY_SPECS["MCX_CRUDE"]["strike_interval"] == 10


def test_emit_happy_path_creates_braincall_and_papertrade(in_memory_db):
    from src.options import commodity_job

    seed = _seed_commodity_call(in_memory_db, ticker="MCX_GOLD",
                                direction="BUY", time_horizon_days=5)

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0):
        commodity_job.commodity_option_emit_job()

    # One option BrainCall created
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "MCX_GOLDM"
    assert oc.option_strike == 65000.0   # banker's rounding 65043 → 65000
    assert oc.option_type == "CE"        # BUY → CE
    assert oc.option_expiry == date(2026, 5, 5)
    assert oc.option_lot_size == 100
    assert oc.option_lots == 1
    assert oc.article_id == f"option-commodity-{seed.call_id}"

    # One PaperTrade created
    trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").all()
    assert len(trades) == 1
    assert trades[0].quantity == 100   # lot_size × lots
    assert trades[0].entry_price == 120.0


def test_emit_sell_call_becomes_pe(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_CRUDE",
                         direction="SELL", time_horizon_days=5)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=6543.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_premium", return_value=80.0):
        commodity_job.commodity_option_emit_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").first()
    assert oc.option_type == "PE"
    assert oc.option_underlying == "MCX_CRUDEOILM"


def test_emit_skips_non_commodity_tickers(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="INFY.NS", direction="BUY")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_unknown_commodity(in_memory_db):
    """MCX_SILVER is not in COMMODITY_SPECS — skip without crash."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_SILVER", direction="BUY")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_low_conviction(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD", conviction=0.5)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_already_emitted(in_memory_db):
    """Re-running on the same source call doesn't double-emit."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65000.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0):
        commodity_job.commodity_option_emit_job()
        # Force re-process by setting last-success to long ago
        sjr = in_memory_db.query(SchedulerJobRun).first()
        sjr.finished_at = datetime.utcnow() - timedelta(hours=24)
        in_memory_db.commit()
        commodity_job.commodity_option_emit_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1


def test_emit_skips_when_open_option_exists_for_same_strike_expiry_type(in_memory_db):
    """Cooldown — already-open position at the same (underlying, strike, expiry, type)."""
    from src.options import commodity_job
    # Pre-create an open option position
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id="dummy", ticker="x",
        direction="BUY", quantity=100, entry_price=100.0,
        notional_inr=10000, status="open",
        asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=65000.0,
        option_expiry=date(2026, 5, 5), option_type="CE",
    ))
    in_memory_db.commit()

    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0):
        commodity_job.commodity_option_emit_job()

    # Still only 1 PaperTrade (the seeded one) — no new option call
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_when_no_spot(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=None):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_skips_when_no_premium(in_memory_db):
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_premium", return_value=None):
        commodity_job.commodity_option_emit_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_emit_one_bad_call_doesnt_kill_run(in_memory_db):
    """Per-call try/except: a failing call is logged but doesn't abort the loop."""
    from src.options import commodity_job
    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")
    _seed_commodity_call(in_memory_db, ticker="MCX_CRUDE")

    def flaky_spot(underlying):
        if underlying == "MCX_GOLDM":
            raise RuntimeError("upstream chaos for gold only")
        return 6543.0

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", side_effect=flaky_spot), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_premium", return_value=80.0):
        commodity_job.commodity_option_emit_job()

    # Crude succeeded, Gold didn't — exactly 1 option call
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    assert option_calls[0].option_underlying == "MCX_CRUDEOILM"


def test_emit_atomic_rollback_on_open_trade_failure(in_memory_db):
    """If open_option_trade raises, the BrainCall add is rolled back too."""
    from src.options import commodity_job

    _seed_commodity_call(in_memory_db, ticker="MCX_GOLD")

    def boom(*args, **kwargs):
        raise RuntimeError("trade insert failed")

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65000.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date(2026, 5, 5)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0), \
         patch("src.options.commodity_job.open_option_trade", side_effect=boom):
        commodity_job.commodity_option_emit_job()

    # No ghost BrainCall
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0
```

- [ ] **Step 2: Run, confirm all fail (module doesn't exist)**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: 12 errors/failures (`ModuleNotFoundError: No module named 'src.options.commodity_job'`).

- [ ] **Step 3: Implement the emit job**

Create `src/options/commodity_job.py`:

```python
"""
commodity_option_emit_job — every 5 min.
commodity_proactive_job — first Monday of each month at 09:30 IST.

Translates high-conviction MCX_GOLD / MCX_CRUDE BrainCalls into commodity
option positions (Goldm / Crudeoilm minis), and opens monthly straddles on
each commodity on the first Monday of the month.

Mirrors src/options/translation_job.py and src/options/proactive_job.py
but with commodity-specific specs and the brain-emits-the-underlying
shortcut (no "translation" — the source call already names the commodity).
"""
import logging
import time
from datetime import datetime, date, timedelta
from typing import Optional
from uuid import uuid4

from src.data.database import (
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.options.chain_fetcher import (
    get_underlying_spot, get_option_premium,
)
from src.options.strike_picker import pick_atm_strike, pick_expiry
from src.options.ledger_helpers import open_option_trade


logger = logging.getLogger(__name__)


CONVICTION_THRESHOLD = 0.75


COMMODITY_SPECS: dict[str, dict] = {
    "MCX_GOLD":  {"upstox_underlying": "MCX_GOLDM",     "lot_size": 100, "strike_interval": 100},
    "MCX_CRUDE": {"upstox_underlying": "MCX_CRUDEOILM", "lot_size": 10,  "strike_interval": 10},
}


def _is_high_conviction_commodity(call: BrainCall) -> bool:
    return (call.ticker in COMMODITY_SPECS
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= CONVICTION_THRESHOLD)


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    return db.query(PaperTrade).filter_by(
        option_underlying=underlying,
        option_strike=strike,
        option_expiry=expiry,
        option_type=option_type,
        status="open",
    ).first() is not None


def _already_emitted(db, source_call_id: str) -> bool:
    return db.query(BrainCall).filter_by(
        article_id=f"option-commodity-{source_call_id}",
        asset_class="option",
    ).first() is not None


def _last_success_timestamp(db) -> Optional[datetime]:
    last = (db.query(SchedulerJobRun)
              .filter_by(job_name="commodity_emit", status="success")
              .order_by(SchedulerJobRun.finished_at.desc())
              .first())
    return last.finished_at if last and last.finished_at else None


def commodity_option_emit_job():
    """Open commodity options for high-conviction MCX_* BrainCalls."""
    db = SessionLocal()
    since = _last_success_timestamp(db) or (datetime.utcnow() - timedelta(hours=1))
    run = SchedulerJobRun(job_name="commodity_emit")
    db.add(run); db.commit()

    emitted = 0
    skipped_low_conv = 0
    skipped_already = 0
    skipped_cooldown = 0
    skipped_no_quote = 0

    try:
        # Only consider source calls from the brain (asset_class='equity'),
        # never option-class BrainCalls — including the ones this job emits.
        candidates = (db.query(BrainCall)
                        .filter(BrainCall.asset_class == "equity",
                                BrainCall.timestamp >= since)
                        .all())
        today = date.today()

        for call in candidates:
            try:
                if not _is_high_conviction_commodity(call):
                    skipped_low_conv += 1
                    continue
                if _already_emitted(db, call.call_id):
                    skipped_already += 1
                    continue

                spec = COMMODITY_SPECS[call.ticker]
                underlying = spec["upstox_underlying"]
                lot_size = spec["lot_size"]

                spot = get_underlying_spot(underlying)
                if spot is None:
                    skipped_no_quote += 1
                    continue
                expiry = pick_expiry(underlying, call.time_horizon_days or 5, today)
                if expiry is None:
                    skipped_no_quote += 1
                    continue
                strike = pick_atm_strike(underlying, spot)
                option_type = "CE" if call.direction == "BUY" else "PE"

                if _has_open_option(db, underlying, strike, expiry, option_type):
                    skipped_cooldown += 1
                    continue

                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
                option_call = BrainCall(
                    call_id=uuid4().hex,
                    article_id=f"option-commodity-{call.call_id}",
                    ticker=synthetic_id,
                    direction="BUY",
                    entry_price=f"premium {premium:.2f}",
                    entry_window="now",
                    stop_loss=None,
                    target_price=None,
                    time_horizon_days=(expiry - today).days,
                    reasoning=(f"Commodity option emit for {call.ticker} {call.direction} "
                               f"({call.tier_conflict}, conv {call.conviction:.2f})"),
                    tier_depth=1,
                    tier_conflict="Confirmed",
                    conviction=call.conviction,
                    ripple_chain_json="[]",
                    source_news_json="[]",
                    per_asset_snapshot_json="{}",
                    thesis_id=uuid4().hex,
                    emit_market_state=call.emit_market_state,
                    data_freshness="fresh",
                    sector=call.sector,
                    generated_by="commodity_emit",
                    hour_bucket=int(time.time() // 3600),
                    asset_class="option",
                    option_underlying=underlying,
                    option_type=option_type,
                    option_strike=float(strike),
                    option_expiry=expiry,
                    option_lot_size=lot_size,
                    option_lots=1,
                    straddle_id=None,
                )
                db.add(option_call)
                try:
                    open_option_trade(
                        db, option_call,
                        premium=premium, lot_size=lot_size, lots=1, straddle_id=None,
                    )
                    emitted += 1
                except Exception:
                    db.rollback()
                    raise
            except Exception as e:
                logger.exception(f"commodity emit failed for {call.call_id}: {e}")

        run.status = "success"
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already} already, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("commodity_emit fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run all the tests**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: 12 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/commodity_job.py tests/unit/test_commodity_job.py
git commit -m "feat(options): commodity_option_emit_job for MCX_GOLD + MCX_CRUDE"
```

---

## Task 5: `commodity_proactive_job` — monthly straddles on each commodity

**Files:**
- Modify: `src/options/commodity_job.py` (add second function + helper)
- Modify: `tests/unit/test_commodity_job.py` (add proactive tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_commodity_job.py`:

```python
def test_proactive_opens_2_legs_per_commodity(in_memory_db):
    from src.options import commodity_job

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot",
               side_effect=lambda u: 65043.0 if u == "MCX_GOLDM" else 6543.0), \
         patch("src.options.commodity_job._monthly_expiry",
               side_effect=lambda u, today: date(2026, 5, 5) if u == "MCX_GOLDM"
                                            else date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_premium",
               side_effect=lambda u, s, e, t: 120.0 if u == "MCX_GOLDM" else 80.0):
        commodity_job.commodity_proactive_job()

    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 4   # 2 commodities × 2 legs

    # Each commodity's two legs share a straddle_id
    straddles = {}
    for c in option_calls:
        straddles.setdefault(c.straddle_id, []).append(c)
    assert len(straddles) == 2
    for legs in straddles.values():
        assert len(legs) == 2
        assert {l.option_type for l in legs} == {"CE", "PE"}


def test_proactive_skips_existing_open_legs(in_memory_db):
    """If both legs of (commodity, strike, expiry) are already open, no new straddle."""
    from src.options import commodity_job

    # Pre-create both legs of a Goldm straddle
    for option_type in ("CE", "PE"):
        in_memory_db.add(PaperTrade(
            trade_id=uuid4().hex, call_id=f"pre-{option_type}",
            ticker="x", direction="BUY", quantity=100, entry_price=100.0,
            notional_inr=10000, status="open",
            asset_class="option",
            option_underlying="MCX_GOLDM", option_strike=65000.0,
            option_expiry=date(2026, 5, 5), option_type=option_type,
        ))
    in_memory_db.commit()

    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot",
               side_effect=lambda u: 65043.0 if u == "MCX_GOLDM" else 6543.0), \
         patch("src.options.commodity_job._monthly_expiry",
               side_effect=lambda u, today: date(2026, 5, 5) if u == "MCX_GOLDM"
                                            else date(2026, 5, 19)), \
         patch("src.options.commodity_job.get_option_premium",
               side_effect=lambda u, s, e, t: 120.0 if u == "MCX_GOLDM" else 80.0):
        commodity_job.commodity_proactive_job()

    # Goldm legs are dedup'd (0 new); Crudeoilm pair opens (2 new) = 2 option calls
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 2
    assert all(c.option_underlying == "MCX_CRUDEOILM" for c in option_calls)


def test_proactive_skips_when_no_spot(in_memory_db):
    from src.options import commodity_job
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=None):
        commodity_job.commodity_proactive_job()
    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0
```

- [ ] **Step 2: Run, confirm 3 new failures**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: 3 new failures (`commodity_proactive_job` and `_monthly_expiry` don't exist yet).

- [ ] **Step 3: Implement proactive job + helper**

Append to `src/options/commodity_job.py`:

```python
def _monthly_expiry(underlying: str, today: date) -> Optional[date]:
    """
    Pick this month's monthly expiry if it has >7 days of buffer; else next month's.
    Falls back to the longest available expiry if neither matches.

    For MCX commodities, 'monthly expiry' = the only expiry in a given calendar
    month (Goldm typically expires on the 5th, Crudeoilm on the 19th-ish).
    """
    from src.options.chain_fetcher import get_available_expiries
    available = get_available_expiries(underlying)
    if not available:
        return None
    cutoff = today + timedelta(days=7)
    this_month = [e for e in available if e.year == today.year and e.month == today.month]
    if this_month:
        latest_this_month = max(this_month)
        if latest_this_month >= cutoff:
            return latest_this_month
    next_year = today.year + (1 if today.month == 12 else 0)
    next_month_num = 1 if today.month == 12 else today.month + 1
    next_month = [e for e in available if e.year == next_year and e.month == next_month_num]
    if next_month:
        return max(next_month)
    return available[-1]


def _emit_proactive_leg(db, *, source_ticker, underlying, strike, expiry,
                        option_type, premium, lot_size, straddle_id) -> None:
    """Create BrainCall + PaperTrade for one leg of a commodity straddle (atomic)."""
    synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                    f"{expiry.isoformat()}")
    today = date.today()
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"option-commodity-proactive-{straddle_id}-{option_type}",
        ticker=synthetic_id,
        direction="BUY",
        entry_price=f"premium {premium:.2f}",
        entry_window="market open",
        stop_loss=None, target_price=None,
        time_horizon_days=(expiry - today).days,
        reasoning=(f"Proactive monthly straddle: {underlying} {strike} "
                   f"{option_type} expiring {expiry.isoformat()} "
                   f"(source commodity {source_ticker})."),
        tier_depth=1, tier_conflict="Confirmed", conviction=0.6,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="commodity_proactive",
        hour_bucket=int(time.time() // 3600),
        asset_class="option",
        option_underlying=underlying,
        option_type=option_type,
        option_strike=float(strike),
        option_expiry=expiry,
        option_lot_size=lot_size,
        option_lots=1,
        straddle_id=straddle_id,
    )
    db.add(bc)
    try:
        open_option_trade(db, bc, premium=premium, lot_size=lot_size,
                          lots=1, straddle_id=straddle_id)
    except Exception:
        db.rollback()
        raise


def commodity_proactive_job():
    """Open monthly ATM straddles on Goldm and Crudeoilm."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="commodity_proactive")
    db.add(run); db.commit()
    summaries: list[str] = []
    today = date.today()
    try:
        for source_ticker, spec in COMMODITY_SPECS.items():
            try:
                underlying = spec["upstox_underlying"]
                lot_size = spec["lot_size"]

                spot = get_underlying_spot(underlying)
                if spot is None:
                    summaries.append(f"{underlying}: skipped (no spot)")
                    continue
                expiry = _monthly_expiry(underlying, today)
                if expiry is None:
                    summaries.append(f"{underlying}: skipped (no expiry)")
                    continue
                strike = pick_atm_strike(underlying, spot)
                straddle_id = uuid4().hex

                legs_emitted = 0
                for option_type in ("CE", "PE"):
                    if _has_open_option(db, underlying, strike, expiry, option_type):
                        continue
                    premium = get_option_premium(underlying, strike, expiry, option_type)
                    if premium is None or premium <= 0:
                        continue
                    _emit_proactive_leg(
                        db, source_ticker=source_ticker, underlying=underlying,
                        strike=strike, expiry=expiry, option_type=option_type,
                        premium=premium, lot_size=lot_size, straddle_id=straddle_id,
                    )
                    legs_emitted += 1
                summaries.append(
                    f"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"
                )
            except Exception as e:
                logger.exception(f"commodity proactive for {source_ticker} failed: {e}")
                summaries.append(f"{source_ticker}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no commodities"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("commodity_proactive fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm all 15 tests pass**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: 15 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/commodity_job.py tests/unit/test_commodity_job.py
git commit -m "feat(options): commodity_proactive_job opens monthly Goldm + Crudeoilm straddles"
```

---

## Task 6: Register both jobs in the scheduler

**Files:**
- Modify: `src/scheduler/scheduler.py`
- Modify: `tests/unit/test_scheduler_lifecycle.py` (if it asserts job count)

- [ ] **Step 1: Check whether the lifecycle test asserts job count**

```bash
grep -n "12\|10\|len.*get_jobs\|number of jobs" tests/unit/test_scheduler_lifecycle.py
```

If a test asserts job count of 10 (or any other number), it'll need updating. Note the line and update in step 4.

- [ ] **Step 2: Add the two job registrations**

Edit `src/scheduler/scheduler.py`. After the existing Phase 4b-i jobs block (the two `add_job` calls that register `option_translation` and `option_proactive`), add a new Phase 4b-iii block:

```python
    # Phase 4b-iii jobs
    from src.options.commodity_job import (
        commodity_option_emit_job, commodity_proactive_job,
    )

    sched.add_job(
        commodity_option_emit_job,
        IntervalTrigger(minutes=5),
        id="commodity_emit",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        commodity_proactive_job,
        # First Monday of each month at 09:30 IST — same idiom as option_proactive
        CronTrigger(day="1-7", day_of_week="mon", hour=9, minute=30, timezone=IST),
        id="commodity_proactive",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
```

- [ ] **Step 3: Update the module docstring**

In `src/scheduler/scheduler.py`, find the docstring at lines 7-11 that currently reads:

```
Both modes register the same 10 jobs (Phases 2-4b-i: news_poll, proactive_scan,
thesis_expiry, cache_cleanup, instant_emit, mark_to_market, daily_digest,
mf_scan, option_translation, option_proactive) against the same in-process
BackgroundScheduler. The flag is purely for reporting via /scheduler/status.
```

Replace with:

```
Both modes register the same 12 jobs (Phases 2-4b-iii: news_poll, proactive_scan,
thesis_expiry, cache_cleanup, instant_emit, mark_to_market, daily_digest,
mf_scan, option_translation, option_proactive, commodity_emit,
commodity_proactive) against the same in-process BackgroundScheduler.
The flag is purely for reporting via /scheduler/status.
```

Also update the `start()` docstring at line 49 from:

```
Initialise and start the BackgroundScheduler with all 10 jobs.
```

to:

```
Initialise and start the BackgroundScheduler with all 12 jobs.
```

- [ ] **Step 4: If a test asserted job count, update it**

If step 1 found a test asserting 10 jobs, update that assertion to 12. Show the diff in the commit.

- [ ] **Step 5: Run the scheduler tests**

```bash
pytest tests/unit/test_scheduler_lifecycle.py tests/unit/test_scheduler_routes.py -v
```

Expected: all pass.

- [ ] **Step 6: Sanity-check by booting the scheduler and listing jobs**

```bash
python -c "
from src.scheduler.scheduler import start, stop
sched = start(embedded_in_api=False)
job_ids = sorted(j.id for j in sched.get_jobs())
print(f'{len(job_ids)} jobs registered:')
for jid in job_ids: print(f'  {jid}')
stop()
" 2>&1 | grep -E '(jobs registered|^  )'
```

Expected output includes 12 lines under "12 jobs registered:" with both `commodity_emit` and `commodity_proactive` listed.

- [ ] **Step 7: Commit**

```bash
git add src/scheduler/scheduler.py tests/unit/test_scheduler_lifecycle.py
git commit -m "feat(scheduler): register commodity_emit + commodity_proactive jobs"
```

---

## Task 7: Integration test (end-to-end commodity emit)

**Files:**
- Create: `tests/integration/test_phase4biii_e2e.py`

- [ ] **Step 1: Write the integration test**

Create `tests/integration/test_phase4biii_e2e.py`:

```python
"""End-to-end: high-conviction commodity BrainCall → option emit + paper trade."""
import time
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.database import (
    Base, BrainCall, PaperTrade, SchedulerJobRun,
)


@pytest.fixture
def in_memory_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    class _NoCloseSession:
        def __init__(self, real): self._real = real
        def __getattr__(self, name): return getattr(self._real, name)
        def close(self): pass

    yield _NoCloseSession(session)
    session.close()
    engine.dispose()


def test_full_pipeline_commodity_call_to_open_paper_trade(in_memory_db):
    """Seed an MCX_GOLD high-conviction call → fire emit → verify PaperTrade lands."""
    from src.options import commodity_job

    # 1. Seed an MCX_GOLD call in the DB
    seed = BrainCall(
        call_id=uuid4().hex,
        article_id=f"e2e-seed-{uuid4().hex}",
        ticker="MCX_GOLD",
        direction="BUY",
        entry_price="market",
        entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5,
        reasoning="e2e seed: gold rallies on Fed dovish pivot",
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed)
    in_memory_db.commit()

    # 2. Mock the broker layer (not the commodity_job itself)
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65043.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_premium", return_value=120.0):
        commodity_job.commodity_option_emit_job()

    # 3. Verify a BrainCall row was created with option metadata
    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "MCX_GOLDM"
    assert oc.option_strike == 65000.0     # banker's round of 65043 at ₹100
    assert oc.option_type == "CE"          # BUY → CE
    assert oc.option_lot_size == 100
    assert oc.article_id == f"option-commodity-{seed.call_id}"
    assert oc.generated_by == "commodity_emit"

    # 4. Verify a PaperTrade row was created
    trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option", status="open").all()
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_price == 120.0
    assert t.quantity == 100               # lot_size 100 × 1 lot
    assert t.notional_inr == 12000.0       # 120 × 100
    # Stop = 50% of entry, Target = 200% of entry per options ledger_helpers
    assert t.stop_loss == 60.0
    assert t.target_price == 240.0

    # 5. Re-fire — already-emitted dedup means 0 new
    sjr = in_memory_db.query(SchedulerJobRun).first()
    sjr.finished_at = datetime.utcnow() - timedelta(hours=24)
    in_memory_db.commit()
    with patch.object(commodity_job, "SessionLocal", return_value=in_memory_db), \
         patch("src.options.commodity_job.get_underlying_spot", return_value=65100.0), \
         patch("src.options.commodity_job.pick_expiry",
               return_value=date.today() + timedelta(days=7)), \
         patch("src.options.commodity_job.get_option_premium", return_value=130.0):
        commodity_job.commodity_option_emit_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1   # still just the one
    assert in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").count() == 1
```

- [ ] **Step 2: Run the integration test**

```bash
pytest tests/integration/test_phase4biii_e2e.py -v
```

Expected: 1 passed.

- [ ] **Step 3: Run the full options test suite to confirm no regressions**

```bash
pytest tests/unit/test_commodity_job.py tests/unit/test_strike_picker.py tests/unit/test_chain_fetcher.py tests/unit/test_translation_job.py tests/unit/test_proactive_job.py tests/unit/test_options_ledger_helpers.py tests/unit/test_mtm_options_dispatch.py tests/unit/test_email_templates_options.py tests/unit/test_ledger_writer_options.py tests/unit/test_scheduler_lifecycle.py tests/integration/test_phase4biii_e2e.py tests/integration/test_phase4b_translation_e2e.py tests/integration/test_phase4b_proactive_straddle_e2e.py tests/integration/test_phase4b_cooldown.py -v
```

Expected: all pass. Phase 4b-i and 4b-ii tests are untouched and should be green.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_phase4biii_e2e.py
git commit -m "test(options): integration test for Phase 4b-iii commodity emit pipeline"
```

---

## Task 8: Documentation — `docs/setup-upstox.md` MCX prerequisite

**Files:**
- Modify: `docs/setup-upstox.md`

- [ ] **Step 1: Add the MCX-segment-enable line to the One-time setup section**

Open `docs/setup-upstox.md`. Find the "## One-time" section (it has 3 numbered steps after the Prerequisites section). After step 3 (Copy the app's API key + secret into your `.env`), insert a new step 4:

```markdown
4. **Enable MCX (Commodity Derivatives) segment** in your Upstox app's Active
   Segments page, in addition to NSE Equity Derivatives. Without MCX enabled,
   commodity option chain fetches return empty and `commodity_emit` /
   `commodity_proactive` jobs will record `0 emitted; ... no_quote` skips.
```

Renumber any subsequent steps. The original step 4 (now step 5) covers running `python -m src.broker.upstox_login`.

- [ ] **Step 2: Add a troubleshooting entry**

In the "## Troubleshooting" section, append:

```markdown
- **Commodity jobs always show `no_quote`:** check that MCX (Commodity
  Derivatives) is enabled in your Upstox app's Active Segments. The chain
  fetcher cannot distinguish "MCX disabled" from "transient network error" —
  both surface as empty data downstream.
```

- [ ] **Step 3: Commit**

```bash
git add docs/setup-upstox.md
git commit -m "docs(commodity): add MCX-segment prerequisite + troubleshooting"
```

---

## Self-Review Checklist (run after Task 8)

- [ ] All 8 commits land on the branch with no skipped tasks.
- [ ] Combined test run is green:
  ```
  pytest tests/unit/test_commodity_job.py tests/unit/test_strike_picker.py tests/unit/test_chain_fetcher.py tests/unit/test_scheduler_lifecycle.py tests/integration/test_phase4biii_e2e.py -v
  ```
- [ ] `chain_fetcher`'s public API still byte-identical:
  ```
  python -c "from src.options.chain_fetcher import get_underlying_spot, get_available_expiries, get_option_premium; print('OK')"
  ```
- [ ] Scheduler boot lists exactly 12 jobs including `commodity_emit` and `commodity_proactive`:
  ```
  python -c "from src.scheduler.scheduler import start, stop; s = start(False); print(sorted(j.id for j in s.get_jobs())); stop()"
  ```
- [ ] User has enabled MCX segment in their Upstox app (out-of-band; this plan doesn't cover it).
- [ ] Live smoke test (post-Upstox-onboarding, optional — done by user when they're ready):
  - Seed an MCX_GOLD high-conviction BrainCall manually
  - Fire `commodity_option_emit_job()` against real Upstox
  - Verify a real PaperTrade with a real Goldm premium lands in `paper_trades`
