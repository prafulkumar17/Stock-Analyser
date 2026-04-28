# Allocation Guard (60/20/20) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a portfolio-level allocation cap (60% equity / 20% MF / 20% options of `LEDGER_STARTING_CAPITAL_INR`) so the now-active live pipeline can't quietly fill the ledger past safe exposure limits.

**Architecture:** New `src/ledger/allocation_guard.py` with two pure functions (`current_exposure`, `can_open`). Each of the 6 trade-opening call sites in the codebase consults `can_open()` BEFORE opening; on `False` it increments a per-job `skipped_cap` counter and continues. Existing `PaperTradeLedger.open_trade()` and `open_option_trade()` helpers stay unchanged.

**Tech Stack:** Python 3.11+, SQLAlchemy. No new dependencies. No schema changes.

**Spec:** `docs/superpowers/specs/2026-04-28-allocation-guard-design.md`

---

## File Structure

**New files:**
- `src/ledger/__init__.py` — empty package marker
- `src/ledger/allocation_guard.py` — guard module (~50 LOC)
- `tests/unit/test_allocation_guard.py` — unit tests (~150 LOC)
- `tests/integration/test_phase4c_e2e.py` — end-to-end portfolio cap test (~120 LOC)

**Modified files (in dependency order):**
- `src/notifier/jobs.py` — add `can_open` check before `ledger.open_trade()` in `instant_emit_job`
- `src/mf/job.py` — add `can_open` check before `ledger.open_trade()` in `mf_scan_job`
- `src/options/translation_job.py` — add `can_open` check before atomic `db.add(option_call)` block
- `src/options/proactive_job.py` — add `can_open` check inside per-leg loop
- `src/options/commodity_job.py` — add `can_open` check in BOTH `commodity_option_emit_job` AND `commodity_proactive_job` (single file with two jobs)
- `tests/unit/test_instant_emit_job.py`, `test_mf_scan_job.py`, `test_translation_job.py`, `test_proactive_job.py`, `test_commodity_job.py` — one new test per file asserting `cap_exceeded` skip path

**Doc file:**
- `.env.example` — add three new optional `ALLOCATION_*_PCT` keys

**Files NOT touched:**
- `src/notifier/ledger.py` (`PaperTradeLedger`) — existing helpers stay simple "always open"
- `src/options/ledger_helpers.py` (`open_option_trade`) — same
- `src/data/database.py` — no schema changes
- `src/scheduler/scheduler.py` — no new jobs (this phase doesn't add scheduler jobs)
- Frontend, brain, email templates, ledger writer

---

## Task 1: Foundation — `allocation_guard` module + unit tests

**Files:**
- Create: `src/ledger/__init__.py`
- Create: `src/ledger/allocation_guard.py`
- Create: `tests/unit/test_allocation_guard.py`

- [ ] **Step 1: Create empty package marker**

`src/ledger/__init__.py` — empty file.

- [ ] **Step 2: Write the failing unit tests**

Create `tests/unit/test_allocation_guard.py`:

```python
"""Tests for the per-asset-class allocation guard."""
import logging
from datetime import date
from uuid import uuid4

import pytest

from src.data.database import PaperTrade


def _add_trade(db, *, asset_class: str, notional: float, status: str = "open"):
    """Insert a minimal PaperTrade row for exposure tests."""
    db.add(PaperTrade(
        trade_id=uuid4().hex,
        call_id=uuid4().hex,
        ticker=f"X-{uuid4().hex[:6]}",
        direction="BUY",
        notional_inr=notional,
        entry_price=100.0,
        quantity=notional / 100.0,
        status=status,
        asset_class=asset_class,
    ))
    db.commit()


# --- current_exposure ---

def test_current_exposure_empty_db_returns_zeros(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    assert current_exposure(in_memory_db) == {
        "equity": 0.0, "mf": 0.0, "option": 0.0,
    }


def test_current_exposure_sums_open_trades_per_asset_class(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=10000)
    _add_trade(in_memory_db, asset_class="equity", notional=15000)
    _add_trade(in_memory_db, asset_class="mf", notional=10000)
    _add_trade(in_memory_db, asset_class="option", notional=2500)
    _add_trade(in_memory_db, asset_class="option", notional=5000)
    exposure = current_exposure(in_memory_db)
    assert exposure["equity"] == 25000.0
    assert exposure["mf"] == 10000.0
    assert exposure["option"] == 7500.0


def test_current_exposure_ignores_closed_trades(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=10000, status="open")
    _add_trade(in_memory_db, asset_class="equity", notional=999999, status="closed_target")
    _add_trade(in_memory_db, asset_class="equity", notional=999999, status="closed_stop")
    assert current_exposure(in_memory_db)["equity"] == 10000.0


def test_current_exposure_handles_unknown_asset_class_gracefully(in_memory_db):
    """A row with an unrecognized asset_class must not crash; just isn't returned."""
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=5000)
    _add_trade(in_memory_db, asset_class="currency", notional=999999)  # not in CAPS
    exposure = current_exposure(in_memory_db)
    assert exposure["equity"] == 5000.0
    assert exposure == {"equity": 5000.0, "mf": 0.0, "option": 0.0}


# --- can_open ---

def test_can_open_returns_true_when_well_under_cap(in_memory_db):
    from src.ledger.allocation_guard import can_open
    _add_trade(in_memory_db, asset_class="equity", notional=100000)  # ₹1L of ₹6L cap
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is True


def test_can_open_returns_false_when_would_exceed_cap(in_memory_db):
    from src.ledger.allocation_guard import can_open
    # Equity cap is 60% of ₹10L = ₹6L. Pre-fill ₹5.95L, try to add ₹10K.
    _add_trade(in_memory_db, asset_class="equity", notional=595000)
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is False


def test_can_open_returns_true_at_exact_boundary(in_memory_db):
    """exposure + notional == cap is allowed (the <= semantic)."""
    from src.ledger.allocation_guard import can_open
    # ₹5.99L + ₹10K = ₹6L exactly == cap
    _add_trade(in_memory_db, asset_class="equity", notional=590000)
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is True


def test_can_open_returns_false_when_already_over_cap(in_memory_db):
    """Defensive: if cap was breached somehow (e.g., env reconfig), no new opens."""
    from src.ledger.allocation_guard import can_open
    _add_trade(in_memory_db, asset_class="equity", notional=700000)  # already over ₹6L
    assert can_open(in_memory_db, asset_class="equity", notional=1) is False


def test_can_open_unknown_asset_class_returns_false(in_memory_db, caplog):
    from src.ledger.allocation_guard import can_open
    with caplog.at_level(logging.WARNING):
        result = can_open(in_memory_db, asset_class="currency", notional=1000)
    assert result is False
    assert any("unknown asset_class" in r.message for r in caplog.records)


def test_check_caps_or_warn_emits_warning_on_misconfigured_pcts(caplog):
    from src.ledger.allocation_guard import _check_caps_or_warn
    with caplog.at_level(logging.WARNING):
        _check_caps_or_warn(equity_pct=0.7, mf_pct=0.4, option_pct=0.2)  # sums to 1.3
    assert any("misconfigured caps" in r.message for r in caplog.records)


def test_check_caps_or_warn_silent_when_well_formed(caplog):
    from src.ledger.allocation_guard import _check_caps_or_warn
    with caplog.at_level(logging.WARNING):
        _check_caps_or_warn(equity_pct=0.6, mf_pct=0.2, option_pct=0.2)  # sums to 1.0
    assert not any("misconfigured caps" in r.message for r in caplog.records)
```

- [ ] **Step 3: Run the tests, confirm all fail**

```bash
pytest tests/unit/test_allocation_guard.py -v
```

Expected: 11 errors (`ModuleNotFoundError: No module named 'src.ledger.allocation_guard'`).

- [ ] **Step 4: Write the implementation**

Create `src/ledger/allocation_guard.py`:

```python
"""
Per-asset-class allocation guard.

Caps total open notional at 60% equity / 20% MF / 20% options of
LEDGER_STARTING_CAPITAL_INR (default ₹10L). All percentages overridable via
ALLOCATION_*_PCT env vars.

Pure functions — no module state beyond computed constants at import time.
"""
import logging
import os
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from src.data.database import PaperTrade


logger = logging.getLogger(__name__)


STARTING_CAPITAL_INR = float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))

EQUITY_PCT = float(os.getenv("ALLOCATION_EQUITY_PCT", "0.60"))
MF_PCT     = float(os.getenv("ALLOCATION_MF_PCT", "0.20"))
OPTION_PCT = float(os.getenv("ALLOCATION_OPTION_PCT", "0.20"))


def _check_caps_or_warn(equity_pct: float, mf_pct: float, option_pct: float) -> None:
    """Log a warning if percentages are misconfigured. Does NOT raise."""
    total = equity_pct + mf_pct + option_pct
    if total > 1.0 or any(p > 1.0 for p in (equity_pct, mf_pct, option_pct)):
        logger.warning(
            "[allocation_guard] misconfigured caps: equity=%.2f mf=%.2f option=%.2f "
            "(sum=%.2f) — caps may exceed total capital",
            equity_pct, mf_pct, option_pct, total,
        )


_check_caps_or_warn(EQUITY_PCT, MF_PCT, OPTION_PCT)


CAPS: dict[str, float] = {
    "equity": STARTING_CAPITAL_INR * EQUITY_PCT,
    "mf":     STARTING_CAPITAL_INR * MF_PCT,
    "option": STARTING_CAPITAL_INR * OPTION_PCT,
}


def current_exposure(db: Session) -> dict[str, float]:
    """
    Sum of notional_inr for status='open' trades, grouped by asset_class.
    Returns dict with keys 'equity', 'mf', 'option' — zero for missing classes.
    Unknown asset_class values in the DB are silently ignored.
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
    Unknown asset_class returns False defensively (with a logged warning).
    """
    if asset_class not in CAPS:
        logger.warning("[allocation_guard] unknown asset_class=%s", asset_class)
        return False
    cap = CAPS[asset_class]
    current = current_exposure(db)[asset_class]
    return (current + notional) <= cap
```

- [ ] **Step 5: Run, confirm all 11 tests pass**

```bash
pytest tests/unit/test_allocation_guard.py -v
```

Expected: 11 passed.

- [ ] **Step 6: Commit**

```bash
git add src/ledger/__init__.py src/ledger/allocation_guard.py tests/unit/test_allocation_guard.py
git commit -m "feat(ledger): allocation_guard with current_exposure + can_open"
```

---

## Task 2: Wire `instant_emit_job` (equity path)

**Files:**
- Modify: `src/notifier/jobs.py`
- Modify: `tests/unit/test_instant_emit_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_instant_emit_job.py`:

```python
def test_instant_emit_skips_when_equity_cap_exceeded(in_memory_db, monkeypatch):
    """When equity exposure is at cap, new equity calls are skipped, not opened."""
    from src.notifier import jobs
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade
    from datetime import datetime
    from uuid import uuid4
    import time

    # Pre-fill equity exposure to exact cap (₹6L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE.NS",
        direction="BUY", notional_inr=CAPS["equity"], entry_price=100.0,
        quantity=CAPS["equity"] / 100.0, status="open", asset_class="equity",
    ))
    in_memory_db.commit()

    # Seed a high-conviction equity BrainCall that would normally open
    seed = BrainCall(
        call_id=uuid4().hex,
        article_id=f"seed-{uuid4().hex}",
        ticker="INFY.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5, reasoning="cap-exceed test",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed); in_memory_db.commit()

    monkeypatch.setattr(jobs, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(jobs, "get_close_price", lambda t: 1500.0)

    jobs.instant_emit_job()

    # No new trade for the seeded call (only the pre-fill remains)
    new_trades = in_memory_db.query(PaperTrade).filter_by(
        ticker="INFY.NS", status="open").all()
    assert len(new_trades) == 0

    # Run summary records cap_exceeded
    from src.data.database import SchedulerJobRun
    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
    assert "1 cap_exceeded" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_instant_emit_job.py::test_instant_emit_skips_when_equity_cap_exceeded -v
```

Expected: FAIL — current code unconditionally opens the trade and the summary doesn't include `cap_exceeded`.

- [ ] **Step 3: Wire the guard into `instant_emit_job`**

Edit `src/notifier/jobs.py`. Add the import near the top (with the other `from src...` imports):

```python
from src.ledger.allocation_guard import can_open
from src.notifier.ledger import PaperTradeLedger, TRADE_SIZE_INR
```

(`TRADE_SIZE_INR` is already imported indirectly via `PaperTradeLedger` but make it explicit for the guard call.)

Find `instant_emit_job` (around line 50). Change the variable initialization at the top of the function:

```python
    opened = 0
    emails_sent = 0
```

To add a `skipped_cap = 0` counter:

```python
    opened = 0
    emails_sent = 0
    skipped_cap = 0
```

Find the per-call body (around line 91-93):

```python
                # Open the new trade (always)
                ledger.open_trade(call, current_price=price)
                opened += 1
```

Replace with:

```python
                # Allocation guard — equity sized at TRADE_SIZE_INR fixed
                if not can_open(db, asset_class="equity", notional=TRADE_SIZE_INR):
                    skipped_cap += 1
                    logger.info(
                        "[instant_emit] equity cap exceeded; skipping call %s",
                        call.call_id,
                    )
                    continue

                ledger.open_trade(call, current_price=price)
                opened += 1
```

Find the success-summary line (around line 121):

```python
        run.summary = f"{opened} trades opened, {emails_sent} emails sent"
```

Replace with:

```python
        run.summary = (f"{opened} trades opened, {emails_sent} emails sent, "
                       f"{skipped_cap} cap_exceeded")
```

- [ ] **Step 4: Run the test, confirm it passes**

```bash
pytest tests/unit/test_instant_emit_job.py::test_instant_emit_skips_when_equity_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all instant_emit tests, confirm no regressions**

```bash
pytest tests/unit/test_instant_emit_job.py -v
```

Expected: all pass (existing tests + the new one).

- [ ] **Step 6: Commit**

```bash
git add src/notifier/jobs.py tests/unit/test_instant_emit_job.py
git commit -m "feat(allocation): wire instant_emit_job equity cap_exceeded check"
```

---

## Task 3: Wire `mf_scan_job`

**Files:**
- Modify: `src/mf/job.py`
- Modify: `tests/unit/test_mf_scan_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_mf_scan_job.py`:

```python
def test_mf_scan_skips_when_mf_cap_exceeded(in_memory_db, monkeypatch):
    """When MF exposure is at cap, new MF picks are skipped, not opened."""
    from src.mf import job as mf_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import PaperTrade, SchedulerJobRun, ActiveSector
    from uuid import uuid4

    # Pre-fill MF exposure to exact cap (₹2L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-MF",
        direction="BUY", notional_inr=CAPS["mf"], entry_price=100.0,
        quantity=CAPS["mf"] / 100.0, status="open", asset_class="mf",
    ))
    in_memory_db.add(ActiveSector(sector="IT", active=True))
    in_memory_db.commit()

    monkeypatch.setattr(mf_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(mf_job, "get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr(mf_job, "pick_top_for_sector",
                        lambda sector, db: {
                            "scheme_code": "120010",
                            "scheme_name": "Test Equity Fund",
                            "category": "sector_it",
                            "latest_nav": 100.0,
                            "sharpe": 1.5,
                        })

    mf_job.mf_scan_job()

    # No new MF trade was opened for "120010"
    new_trades = in_memory_db.query(PaperTrade).filter_by(
        ticker="120010", status="open").all()
    assert len(new_trades) == 0

    # Run summary records cap_exceeded
    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="mf_scan")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_mf_scan_job.py::test_mf_scan_skips_when_mf_cap_exceeded -v
```

Expected: FAIL.

- [ ] **Step 3: Wire the guard into `mf_scan_job`**

Edit `src/mf/job.py`. Add the import near the top:

```python
from src.ledger.allocation_guard import can_open
from src.notifier.ledger import PaperTradeLedger, TRADE_SIZE_INR
```

(Replace the existing `from src.notifier.ledger import PaperTradeLedger` if present.)

In `mf_scan_job`, find the per-sector body (around lines 77-92). Change:

```python
        for sector in active:
            try:
                pick = pick_top_for_sector(sector, db)
                if pick is None:
                    summaries.append(f"{sector}: skipped (no eligible funds)")
                    continue
                call = _emit_call(db, sector, pick)
                ledger.open_trade(call, current_price=pick["latest_nav"])
```

To insert the guard between the call emission and the trade open:

```python
        for sector in active:
            try:
                pick = pick_top_for_sector(sector, db)
                if pick is None:
                    summaries.append(f"{sector}: skipped (no eligible funds)")
                    continue
                # Allocation guard — MF sized at TRADE_SIZE_INR fixed
                if not can_open(db, asset_class="mf", notional=TRADE_SIZE_INR):
                    summaries.append(f"{sector}: skipped (cap_exceeded)")
                    continue
                call = _emit_call(db, sector, pick)
                ledger.open_trade(call, current_price=pick["latest_nav"])
```

Note: we put the guard AFTER the `pick_top_for_sector` call (because we need to know we have a real pick before checking) but BEFORE `_emit_call` so we don't pollute `BrainCall` rows for skipped picks.

- [ ] **Step 4: Run, confirm new test passes**

```bash
pytest tests/unit/test_mf_scan_job.py::test_mf_scan_skips_when_mf_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all mf_scan tests**

```bash
pytest tests/unit/test_mf_scan_job.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/mf/job.py tests/unit/test_mf_scan_job.py
git commit -m "feat(allocation): wire mf_scan_job MF cap_exceeded check"
```

---

## Task 4: Wire `option_translation_job`

**Files:**
- Modify: `src/options/translation_job.py`
- Modify: `tests/unit/test_translation_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_translation_job.py`:

```python
def test_translation_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """High-conviction equity call that would translate to an option is skipped at cap."""
    from src.options import translation_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
    from datetime import datetime, date
    from uuid import uuid4
    import time

    # Pre-fill option exposure to exact cap (₹2L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="NIFTY", option_strike=24500.0,
        option_expiry=date(2026, 4, 30), option_type="CE",
    ))
    in_memory_db.commit()

    # Seed a high-conviction equity call in IT sector (translates to NIFTY option)
    seed = BrainCall(
        call_id=uuid4().hex, article_id=f"seed-{uuid4().hex}",
        ticker="INFY.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5, reasoning="cap-exceed test",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    in_memory_db.add(seed); in_memory_db.commit()

    monkeypatch.setattr(translation_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 24500.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, t: date(2026, 4, 30))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 50.0)  # premium × 50 lot = ₹2500 notional

    translation_job.option_translation_job()

    # No new option BrainCall (still just the pre-fill PaperTrade, no option BrainCalls)
    option_calls = in_memory_db.query(BrainCall).filter_by(asset_class="option").all()
    assert len(option_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_translation")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_translation_job.py::test_translation_skips_when_option_cap_exceeded -v
```

Expected: FAIL — option translation currently doesn't check cap.

- [ ] **Step 3: Wire the guard into `option_translation_job`**

Edit `src/options/translation_job.py`. Add the import near the top:

```python
from src.ledger.allocation_guard import can_open
```

In `option_translation_job`, find the `skipped_*` counter initializations (around lines 78-82):

```python
    emitted = 0
    skipped_low_conv = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_already_translated = 0
    skipped_unsupported_sector = 0
```

Add `skipped_cap = 0`:

```python
    emitted = 0
    skipped_low_conv = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_already_translated = 0
    skipped_unsupported_sector = 0
    skipped_cap = 0
```

Find the block AFTER `premium = get_option_premium(...)` and BEFORE the `synthetic_id = ...` block (around lines 121-127):

```python
                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
```

Insert the guard between them:

```python
                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                # Allocation guard — option notional = premium * lot_size * lots(=1)
                notional = premium * lot_size
                if not can_open(db, asset_class="option", notional=notional):
                    skipped_cap += 1
                    logger.info(
                        "[option_translation] option cap exceeded; skipping %s",
                        call.call_id,
                    )
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
```

Find the success-summary block (around lines 178-186):

```python
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already_translated} already, "
            f"{skipped_unsupported_sector} sector, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote"
        )
```

Append `cap_exceeded`:

```python
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already_translated} already, "
            f"{skipped_unsupported_sector} sector, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote, "
            f"{skipped_cap} cap_exceeded"
        )
```

- [ ] **Step 4: Run, confirm new test passes**

```bash
pytest tests/unit/test_translation_job.py::test_translation_skips_when_option_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all translation_job tests**

```bash
pytest tests/unit/test_translation_job.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/options/translation_job.py tests/unit/test_translation_job.py
git commit -m "feat(allocation): wire option_translation_job cap_exceeded check"
```

---

## Task 5: Wire `option_proactive_job`

**Files:**
- Modify: `src/options/proactive_job.py`
- Modify: `tests/unit/test_proactive_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_proactive_job.py`:

```python
def test_proactive_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """When option exposure is at cap, no new straddle legs open."""
    from src.options import proactive_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
    from datetime import date
    from uuid import uuid4

    # Pre-fill option exposure to exact cap
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="NIFTY", option_strike=24500.0,
        option_expiry=date(2026, 4, 30), option_type="CE",
    ))
    in_memory_db.commit()

    monkeypatch.setattr(proactive_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 24500.0 if u == "NIFTY" else 52000.0)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date(2026, 5, 28))
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        lambda u, s, e, t: 50.0)

    proactive_job.option_proactive_job()

    # No new option BrainCalls (still just the pre-fill PaperTrade, no proactive calls)
    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="option_proactive").all()
    assert len(proactive_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="option_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    # Per-leg `0 legs` summary should appear for both underlyings
    assert "0 legs" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_proactive_job.py::test_proactive_skips_when_option_cap_exceeded -v
```

Expected: FAIL — proactive_job currently doesn't check cap.

- [ ] **Step 3: Wire the guard into the per-leg loop**

Edit `src/options/proactive_job.py`. Add the import near the top:

```python
from src.ledger.allocation_guard import can_open
```

Find the per-leg loop in `option_proactive_job` (around lines 130-139):

```python
                legs_emitted = 0
                for option_type in ("CE", "PE"):
                    if _has_open_option(db, underlying, strike, expiry, option_type):
                        continue
                    premium = get_option_premium(underlying, strike, expiry, option_type)
                    if premium is None or premium <= 0:
                        continue
                    _emit_leg(db, underlying=underlying, strike=strike,
                              expiry=expiry, option_type=option_type,
                              premium=premium, straddle_id=straddle_id)
                    legs_emitted += 1
```

Insert the guard between the premium check and `_emit_leg`:

```python
                legs_emitted = 0
                for option_type in ("CE", "PE"):
                    if _has_open_option(db, underlying, strike, expiry, option_type):
                        continue
                    premium = get_option_premium(underlying, strike, expiry, option_type)
                    if premium is None or premium <= 0:
                        continue
                    # Allocation guard — per-leg notional = premium * lot_size * lots(=1)
                    lot_size = _lot_size_for(underlying)
                    if not can_open(db, asset_class="option",
                                    notional=premium * lot_size):
                        logger.info(
                            "[option_proactive] cap exceeded for %s leg %s; skipping",
                            underlying, option_type,
                        )
                        continue
                    _emit_leg(db, underlying=underlying, strike=strike,
                              expiry=expiry, option_type=option_type,
                              premium=premium, straddle_id=straddle_id)
                    legs_emitted += 1
```

(`_lot_size_for` is already defined in this file; we just call it in the guard's notional computation. `_emit_leg` will recompute it internally — minor duplication but keeps the guard self-contained.)

The summary line `f"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"` already correctly reports `0 legs` when nothing opens — no summary-format change needed.

- [ ] **Step 4: Run, confirm new test passes**

```bash
pytest tests/unit/test_proactive_job.py::test_proactive_skips_when_option_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all proactive_job tests**

```bash
pytest tests/unit/test_proactive_job.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/options/proactive_job.py tests/unit/test_proactive_job.py
git commit -m "feat(allocation): wire option_proactive_job per-leg cap_exceeded check"
```

---

## Task 6: Wire `commodity_option_emit_job`

**Files:**
- Modify: `src/options/commodity_job.py`
- Modify: `tests/unit/test_commodity_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_commodity_job.py`:

```python
def test_commodity_emit_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """High-conviction MCX_GOLD call is skipped when option exposure is at cap."""
    from src.options import commodity_job
    from src.ledger.allocation_guard import CAPS
    from datetime import date

    # Pre-fill option exposure to exact cap
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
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

    # No new option BrainCall created
    option_calls = in_memory_db.query(BrainCall).filter_by(asset_class="option").all()
    assert len(option_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="commodity_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_commodity_job.py::test_commodity_emit_skips_when_option_cap_exceeded -v
```

Expected: FAIL.

- [ ] **Step 3: Wire the guard into `commodity_option_emit_job`**

Edit `src/options/commodity_job.py`. Add the import near the top:

```python
from src.ledger.allocation_guard import can_open
```

Find the `skipped_*` counters in `commodity_option_emit_job` (around lines 80-84):

```python
    emitted = 0
    skipped_low_conv = 0
    skipped_already = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
```

Add `skipped_cap = 0`:

```python
    emitted = 0
    skipped_low_conv = 0
    skipped_already = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_cap = 0
```

Find the block AFTER `premium = ...` and BEFORE the `synthetic_id = ...` block (around lines 124-129):

```python
                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
```

Insert the guard:

```python
                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                # Allocation guard — option notional = premium * lot_size * lots(=1)
                if not can_open(db, asset_class="option",
                                notional=premium * lot_size):
                    skipped_cap += 1
                    logger.info(
                        "[commodity_emit] option cap exceeded; skipping %s",
                        call.call_id,
                    )
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
```

Find the success-summary block (around lines 178-184):

```python
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already} already, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote"
        )
```

Append `cap_exceeded`:

```python
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already} already, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote, "
            f"{skipped_cap} cap_exceeded"
        )
```

- [ ] **Step 4: Run, confirm new test passes**

```bash
pytest tests/unit/test_commodity_job.py::test_commodity_emit_skips_when_option_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all commodity_job tests**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/options/commodity_job.py tests/unit/test_commodity_job.py
git commit -m "feat(allocation): wire commodity_option_emit_job cap_exceeded check"
```

---

## Task 7: Wire `commodity_proactive_job`

**Files:**
- Modify: `src/options/commodity_job.py` (same file as Task 6, different function)
- Modify: `tests/unit/test_commodity_job.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_commodity_job.py`:

```python
def test_commodity_proactive_skips_when_option_cap_exceeded(in_memory_db, monkeypatch):
    """Proactive straddle skips legs that would breach the option cap."""
    from src.options import commodity_job
    from src.ledger.allocation_guard import CAPS
    from datetime import date

    # Pre-fill option exposure to exact cap
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-OPT",
        direction="BUY", notional_inr=CAPS["option"], entry_price=100.0,
        quantity=CAPS["option"] / 100.0, status="open", asset_class="option",
        option_underlying="MCX_GOLDM", option_strike=65000.0,
        option_expiry=date(2026, 5, 5), option_type="CE",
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

    # No new proactive option BrainCalls
    proactive_calls = in_memory_db.query(BrainCall).filter_by(
        generated_by="commodity_proactive").all()
    assert len(proactive_calls) == 0

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="commodity_proactive")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    # Both underlyings should report 0 legs because cap blocked them
    assert "0 legs" in (last_run.summary or "")
```

- [ ] **Step 2: Run, confirm test fails**

```bash
pytest tests/unit/test_commodity_job.py::test_commodity_proactive_skips_when_option_cap_exceeded -v
```

Expected: FAIL.

- [ ] **Step 3: Wire the guard into the per-leg loop of `commodity_proactive_job`**

Edit `src/options/commodity_job.py`. Find the per-leg loop in `commodity_proactive_job` (around lines 287-300):

```python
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
```

Insert the guard between the premium check and `_emit_proactive_leg`:

```python
                legs_emitted = 0
                for option_type in ("CE", "PE"):
                    if _has_open_option(db, underlying, strike, expiry, option_type):
                        continue
                    premium = get_option_premium(underlying, strike, expiry, option_type)
                    if premium is None or premium <= 0:
                        continue
                    # Allocation guard — per-leg notional = premium * lot_size * lots(=1)
                    if not can_open(db, asset_class="option",
                                    notional=premium * lot_size):
                        logger.info(
                            "[commodity_proactive] cap exceeded for %s leg %s; skipping",
                            underlying, option_type,
                        )
                        continue
                    _emit_proactive_leg(
                        db, source_ticker=source_ticker, underlying=underlying,
                        strike=strike, expiry=expiry, option_type=option_type,
                        premium=premium, lot_size=lot_size, straddle_id=straddle_id,
                    )
                    legs_emitted += 1
```

(`can_open` is already imported by Task 6. The summary format `"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"` already handles the 0-legs case — no summary change.)

- [ ] **Step 4: Run, confirm new test passes**

```bash
pytest tests/unit/test_commodity_job.py::test_commodity_proactive_skips_when_option_cap_exceeded -v
```

Expected: PASS.

- [ ] **Step 5: Run all commodity_job tests**

```bash
pytest tests/unit/test_commodity_job.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/options/commodity_job.py tests/unit/test_commodity_job.py
git commit -m "feat(allocation): wire commodity_proactive_job per-leg cap_exceeded check"
```

---

## Task 8: End-to-end integration test

**Files:**
- Create: `tests/integration/test_phase4c_e2e.py`

- [ ] **Step 1: Write the integration test**

Create `tests/integration/test_phase4c_e2e.py`:

```python
"""End-to-end portfolio cap behavior: 60 equity calls fit at cap, 61st bounces."""
import time
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, EmailLog,
)


def _seed_equity_call(db, ticker: str) -> BrainCall:
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"e2e-{uuid4().hex}",
        ticker=ticker,
        direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=None, target_price=None,
        time_horizon_days=5,
        reasoning="phase4c e2e seed",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="brain",
        timestamp=datetime.utcnow(),
        hour_bucket=int(time.time() // 3600),
        asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


@pytest.mark.integration
def test_60_equity_calls_fit_61st_bounces_then_resumes_after_close(in_memory_db):
    """
    Equity cap is 60% of ₹10L = ₹6L. TRADE_SIZE_INR is ₹10K. Math: 60 trades exactly.

    Scenario:
      1. Seed 60 high-conviction equity calls → fire instant_emit → 60 trades open
      2. Seed 1 more (61st) → fire again → 0 new trades, summary shows 1 cap_exceeded
      3. Manually close 1 of the 60 open trades → fire again → 1 new trade opens
    """
    from src.notifier import jobs

    # 1. Seed 60 calls and fire
    for i in range(60):
        _seed_equity_call(in_memory_db, ticker=f"STK{i:02d}.NS")

    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_1 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_1 == 60, f"expected 60 trades, got {open_count_1}"

    # 2. Seed 61st call, fire again, expect cap_exceeded
    seed_61 = _seed_equity_call(in_memory_db, ticker="STK60.NS")
    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_2 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_2 == 60, f"61st should not have opened; got {open_count_2}"

    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="instant_emit")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "1 cap_exceeded" in last_run.summary

    # 3. Manually close one of the open trades
    one_to_close = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").first()
    one_to_close.status = "closed_target"
    one_to_close.realized_pnl_inr = 1000.0
    in_memory_db.commit()

    # Fire again — the 61st call should now succeed
    with patch.object(jobs, "SessionLocal", return_value=in_memory_db), \
         patch.object(jobs, "get_close_price", return_value=1500.0):
        jobs.instant_emit_job()

    open_count_3 = in_memory_db.query(PaperTrade).filter_by(
        status="open", asset_class="equity").count()
    assert open_count_3 == 60, f"after close+open, should still be 60; got {open_count_3}"

    # The 61st call should now have a paper trade
    new_trade = in_memory_db.query(PaperTrade).filter_by(
        call_id=seed_61.call_id).first()
    assert new_trade is not None
    assert new_trade.ticker == "STK60.NS"
    assert new_trade.status == "open"
```

- [ ] **Step 2: Run the integration test**

```bash
pytest tests/integration/test_phase4c_e2e.py -v
```

Expected: 1 passed.

- [ ] **Step 3: Run the broader options + integration suite to confirm no regressions**

```bash
pytest tests/unit/test_allocation_guard.py tests/unit/test_instant_emit_job.py tests/unit/test_mf_scan_job.py tests/unit/test_translation_job.py tests/unit/test_proactive_job.py tests/unit/test_commodity_job.py tests/integration/test_phase4c_e2e.py tests/integration/test_phase4biii_e2e.py tests/integration/test_phase4b_translation_e2e.py tests/integration/test_phase4b_proactive_straddle_e2e.py tests/integration/test_phase4b_cooldown.py tests/integration/test_phase3_e2e.py tests/integration/test_phase4a_e2e.py -v
```

Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_phase4c_e2e.py
git commit -m "test(allocation): integration test for 60/20/20 cap behavior"
```

---

## Task 9: Update `.env.example`

**Files:**
- Modify: `.env.example`

- [ ] **Step 1: Add the three new optional keys**

Open `.env.example`. Find a logical insertion point — after the existing `LEDGER_*` keys if any, or in a new "Allocation caps" block. Insert:

```bash
# === Allocation caps (Phase 4c) ===
# Per-asset-class limits as fraction of LEDGER_STARTING_CAPITAL_INR.
# Defaults to 60% equity, 20% MF, 20% options. Sum must be <= 1.0.
# Trades that would breach a cap are skipped (recorded as `cap_exceeded` in
# scheduler run summaries).
ALLOCATION_EQUITY_PCT=0.60
ALLOCATION_MF_PCT=0.20
ALLOCATION_OPTION_PCT=0.20
```

If `LEDGER_STARTING_CAPITAL_INR` isn't already in `.env.example`, also add it:

```bash
LEDGER_STARTING_CAPITAL_INR=1000000   # ₹10L paper-trading capital (Phase 3)
```

- [ ] **Step 2: Commit**

```bash
git add .env.example
git commit -m "docs(allocation): add ALLOCATION_*_PCT keys to .env.example"
```

---

## Self-Review Checklist (run after Task 9)

- [ ] All 9 commits land on the branch with no skipped tasks.
- [ ] Combined unit + integration test run is green:
  ```
  pytest tests/unit/test_allocation_guard.py tests/unit/test_instant_emit_job.py tests/unit/test_mf_scan_job.py tests/unit/test_translation_job.py tests/unit/test_proactive_job.py tests/unit/test_commodity_job.py tests/integration/ -v
  ```
- [ ] Scheduler boot still lists 12 jobs (this phase doesn't add jobs):
  ```
  python -c "from src.scheduler.scheduler import start, stop; s = start(False); print(sorted(j.id for j in s.get_jobs())); stop()"
  ```
- [ ] All 6 trade-opening sites consult `can_open` before opening:
  ```
  grep -n "can_open" src/notifier/jobs.py src/mf/job.py src/options/translation_job.py src/options/proactive_job.py src/options/commodity_job.py
  ```
  Expected: 1 hit per file (5 files), with `commodity_job.py` having 2 hits (emit + proactive) = 6 total.
- [ ] All 5 affected job summaries include `cap_exceeded` token:
  ```
  grep -n "cap_exceeded" src/notifier/jobs.py src/mf/job.py src/options/translation_job.py src/options/proactive_job.py src/options/commodity_job.py
  ```
  Note: `proactive_job` and `commodity_proactive_job` use the per-leg `0 legs` summary format (no separate counter), so the only matches are in `instant_emit`, `mf_scan`, `option_translation`, and `commodity_emit` summary strings.
- [ ] No accidental schema changes:
  ```
  git diff 79a15df..HEAD -- src/data/database.py
  ```
  Expected: empty.
