# Post-Entry Position Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the book converting peak unrealized profit into realized losses, by adding a breakeven ratchet and a proportional trailing stop that revise exit levels as a position runs.

**Architecture:** A single pure function, `trail_floor_inr(...)`, computes the P&L floor a position must stay above. It is called from `evaluate_exit` (equity) and `evaluate_exit_option` (options), in both cases after the stop check and before the time/expiry checks. It reads `mfe_inr`, which is already maintained on every mark by `_update_excursion` and already stored as direction-aware P&L in rupees — so no schema migration is needed for the exit logic, and BUY/SELL/REVERSE share one code path. A separate `position_snapshots` table records daily indicator and news state per open position so that a future indicator-driven exit can be backtested.

**Tech Stack:** Python 3.14, SQLAlchemy, pytest, APScheduler, pandas, yfinance.

## Global Constraints

- Exit price is booked at the **live mark** (`current_price` / `current_premium`), never at the computed floor. This is intentionally more conservative than the existing target/stop convention, which books at the level.
- The fixed target and the hard stop keep priority over the trail. Order is: target → stop → trail → time.
- Every tier is independently disableable by setting its env knob to `0`.
- The trail never fires when `mfe_inr` is `None`, when `notional_inr` is `None` or `0`, or when `mfe_inr <= 0`.
- Defaults: equity `TRAIL_BE_ARM_PCT=0.5`, `TRAIL_ARM_PCT=1.0`, `TRAIL_KEEP_PCT=60`; options `OPTION_TRAIL_BE_ARM_PCT=5`, `OPTION_TRAIL_ARM_PCT=10`, `OPTION_TRAIL_KEEP_PCT=50`.
- `BE_ARM_PCT` and `ARM_PCT` are percentages of `notional_inr`. `KEEP_PCT` is a percentage of the peak *gain* (`mfe_inr`). Different denominators, deliberately.
- Run pytest with `-p no:randomly` when verifying a single test file — the suite has `pytest-randomly` installed and order-dependent flakes exist.
- Baseline on this branch, measured: **823 passed, 7 failed, 4 skipped.** Those 7 failures are pre-existing and must not grow. They are: `test_brain_reverse::test_reverse_flow`, `test_brain_atomicity`, `test_brain_e2e`, `test_commodity_job`, `test_mcx_technical_agent`, `test_mtm_options_dispatch`, `test_proposals_service`.
- Any new option test using ≤5 DTE **must** pin the clock by monkeypatching `helpers._now_ist`, or it will pass in the morning and fail after 15:15 IST.
- Build option expiries as `date.today() + timedelta(days=dte)`, never off a hardcoded base date. The expiry-day-minus-1 rule reads `date.today()` directly (`ledger_helpers.py:281`) and is **not** redirected by pinning `_now_ist`, so a fixed base date drifts into that rule as the calendar advances. (`tests/unit/test_option_no_overnight_expiry_week.py:57` has this latent bug already — pre-existing, out of scope here, but do not copy the pattern.)

---

### Task 1: The trail floor calculation

A pure function with no DB and no I/O, so every threshold and guard is testable in isolation. Both callers use it.

**Files:**
- Create: `src/notifier/trail.py`
- Test: `tests/unit/test_trail_floor.py`

**Interfaces:**
- Consumes: nothing (leaf module).
- Produces: `trail_floor_inr(mfe_inr: float | None, notional_inr: float | None, be_arm_pct: float, arm_pct: float, keep_pct: float) -> float | None` — returns the P&L floor in rupees that the position must stay above, or `None` when no tier is armed or a guard rejects the inputs. Callers exit when current unrealized P&L `<=` the returned floor.

- [ ] **Step 1: Write the failing tests**

```python
"""
The trail floor: how much of a position's peak gain it is allowed to give back.

Every exit level in the system used to be computed once at open and never
revised. Across 374 closed trades the book reached +1,13,239 in peak unrealized
profit and booked -16,854. The fixed target captured 83% of its peak; every
other exit path captured essentially nothing.

Two tiers, both derived from mfe_inr (already maintained on every mark, already
stored as direction-aware P&L in rupees):

    tier 1  breakeven  armed at peak >= be_arm_pct of notional -> floor 0
    tier 2  trail      armed at peak >= arm_pct    of notional -> floor mfe*keep

The floor is the max of whichever tiers are armed.
"""
import pytest

from src.notifier.trail import trail_floor_inr


# Equity defaults, used unless a test is specifically about other values.
BE, ARM, KEEP = 0.5, 1.0, 60.0


def test_no_tier_armed_below_breakeven_threshold():
    """Peak of 0.3% on a 10,000 position is below the 0.5% breakeven arm."""
    assert trail_floor_inr(30.0, 10000.0, BE, ARM, KEEP) is None


def test_breakeven_arms_exactly_at_threshold():
    """0.5% of 10,000 is 50. At exactly the threshold the tier is armed."""
    assert trail_floor_inr(50.0, 10000.0, BE, ARM, KEEP) == 0.0


def test_breakeven_only_between_the_two_thresholds():
    """Peak 0.8% — past breakeven, short of the 1.0% trail arm."""
    assert trail_floor_inr(80.0, 10000.0, BE, ARM, KEEP) == 0.0


def test_trail_arms_exactly_at_threshold():
    """1.0% of 10,000 is 100; keep 60% of the peak gain."""
    assert trail_floor_inr(100.0, 10000.0, BE, ARM, KEEP) == pytest.approx(60.0)


def test_trail_supersedes_breakeven_once_armed():
    """Both tiers armed at peak 3%; the trail floor (180) is the binding one."""
    assert trail_floor_inr(300.0, 10000.0, BE, ARM, KEEP) == pytest.approx(180.0)


def test_floor_is_the_max_of_armed_tiers():
    """A keep so low the trail floor falls under breakeven — breakeven wins.

    Guards against a config where KEEP is set near zero: the floor must never
    drop below breakeven once the breakeven tier has armed.
    """
    assert trail_floor_inr(100.0, 10000.0, BE, ARM, keep_pct=0.0) == 0.0


def test_none_mfe_is_rejected():
    """Trades predating excursion tracking (15 option rows) have mfe NULL."""
    assert trail_floor_inr(None, 10000.0, BE, ARM, KEEP) is None


def test_zero_and_none_notional_are_rejected():
    """No denominator for peak_pct — cannot arm anything."""
    assert trail_floor_inr(100.0, 0.0, BE, ARM, KEEP) is None
    assert trail_floor_inr(100.0, None, BE, ARM, KEEP) is None


def test_never_green_is_rejected():
    """A position that only ever lost has no gain to protect; the hard stop
    owns that trade. Without this guard a negative mfe would produce a floor
    ABOVE the current P&L and close every losing position instantly."""
    assert trail_floor_inr(-500.0, 10000.0, BE, ARM, KEEP) is None
    assert trail_floor_inr(0.0, 10000.0, BE, ARM, KEEP) is None


def test_breakeven_tier_disabled_with_zero():
    """be_arm=0 disables tier 1; the trail still arms at 1%."""
    assert trail_floor_inr(80.0, 10000.0, 0.0, ARM, KEEP) is None
    assert trail_floor_inr(100.0, 10000.0, 0.0, ARM, KEEP) == pytest.approx(60.0)


def test_trail_tier_disabled_with_zero():
    """arm=0 disables tier 2; breakeven still arms at 0.5%."""
    assert trail_floor_inr(300.0, 10000.0, BE, 0.0, KEEP) == 0.0


def test_both_tiers_disabled_returns_none():
    assert trail_floor_inr(300.0, 10000.0, 0.0, 0.0, KEEP) is None


def test_option_defaults_need_a_much_larger_move():
    """Option premium moves ~80x the underlying's percentage move, so a 1% arm
    would trigger on noise. At option defaults, 1% of notional arms nothing."""
    assert trail_floor_inr(100.0, 10000.0, 5.0, 10.0, 50.0) is None
    assert trail_floor_inr(1000.0, 10000.0, 5.0, 10.0, 50.0) == pytest.approx(500.0)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_trail_floor.py -v -p no:randomly`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.notifier.trail'`

- [ ] **Step 3: Write the implementation**

```python
"""
Trailing-exit floor for open positions.

Every exit level used to be computed once, at open, from a price snapshot, and
never revised — nothing changed its mind about a position based on what that
position actually did. Measured over 374 closed trades, the book reached
+1,13,239 in peak unrealized profit and converted it to -16,854.

Capture rate by exit reason told the story: closed_target kept 83% of its peak,
closed_time kept 0% of +35,543 across 130 trades, and closed_stop gave back
75,725. The machinery works wherever a level is defined; nowhere else revises.

This module computes the floor. It is deliberately pure — no DB, no clock, no
I/O — so the thresholds can be tested exhaustively and the same logic can serve
both the equity and option paths.
"""
from typing import Optional


def trail_floor_inr(
    mfe_inr: Optional[float],
    notional_inr: Optional[float],
    be_arm_pct: float,
    arm_pct: float,
    keep_pct: float,
) -> Optional[float]:
    """
    The P&L floor (in rupees) an open position must stay above.

    Two tiers arm off the peak gain as a percentage of position size:

        peak_pct >= be_arm_pct  ->  floor 0            (exit at entry)
        peak_pct >= arm_pct     ->  floor mfe * keep   (give back 1-keep)

    The floor is the max of the armed tiers, so the breakeven tier acts as a
    hard base that a low `keep_pct` cannot undercut.

    Returns None when nothing is armed or the inputs cannot support the
    calculation — callers must treat None as "the trail has no opinion", not
    as a floor of zero.

    Note the two denominators: arming is measured against position size
    (`notional_inr`), the trail against how far the position actually ran
    (`mfe_inr`). That is intentional.
    """
    # No high-water mark recorded (trades predating excursion tracking), or no
    # position size to measure the peak against.
    if mfe_inr is None or not notional_inr:
        return None

    # Never went green. There is no gain to protect, and a negative floor here
    # would sit above the current P&L and close every losing trade instantly.
    if mfe_inr <= 0:
        return None

    peak_pct = 100.0 * mfe_inr / notional_inr

    floors = []
    if be_arm_pct > 0 and peak_pct >= be_arm_pct:
        floors.append(0.0)
    if arm_pct > 0 and peak_pct >= arm_pct:
        floors.append(mfe_inr * keep_pct / 100.0)

    if not floors:
        return None
    return max(floors)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_trail_floor.py -v -p no:randomly`
Expected: PASS — 13 passed

- [ ] **Step 5: Commit**

```bash
git add src/notifier/trail.py tests/unit/test_trail_floor.py
git commit -m "feat(trail): add two-tier trailing exit floor calculation"
```

---

### Task 2: Wire the trail into the equity exit path

**Files:**
- Modify: `src/notifier/ledger.py` (imports near line 1-30; `evaluate_exit` at line 300-339)
- Test: `tests/unit/test_trail_equity_exit.py`

**Interfaces:**
- Consumes: `trail_floor_inr` from Task 1.
- Produces: exit status string `"closed_trail"`, used by Task 4's performance report change. Module constants `TRAIL_BE_ARM_PCT`, `TRAIL_ARM_PCT`, `TRAIL_KEEP_PCT` on `src.notifier.ledger`, which tests monkeypatch.

- [ ] **Step 1: Write the failing tests**

```python
"""
The trailing exit on the equity path.

45% of losing trades were up >=0.5% at some point. For closed_stop trades the
gain provably preceded the loss — such a trade ends at its MAE — so a ratchet
would definitively have caught them.

The trail sits between the stop and the time expiry: target and stop keep
priority (if both stop and trail are true, the stop is lower, so booking the
stop is the honest outcome), and it must beat the 5-day timer, which is the
system's single largest capture failure at 130 trades, +35,543 peak, +6 booked.
"""
from datetime import datetime, timedelta

import pytest

import src.notifier.ledger as ledger_mod
from src.data.database import PaperTrade
from src.notifier.ledger import PaperTradeLedger


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(ledger_mod.paper_broker, "mirror_close", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _equity_trail_defaults(monkeypatch):
    monkeypatch.setattr(ledger_mod, "TRAIL_BE_ARM_PCT", 0.5)
    monkeypatch.setattr(ledger_mod, "TRAIL_ARM_PCT", 1.0)
    monkeypatch.setattr(ledger_mod, "TRAIL_KEEP_PCT", 60.0)


def _trade(db, *, direction="BUY", entry=100.0, qty=100.0,
           stop=None, target=None, mfe=None, days_left=5):
    """An open equity position. stop/target default far away so only the trail
    can fire; pass them explicitly to test precedence."""
    if stop is None:
        stop = 1.0 if direction == "BUY" else 9999.0
    if target is None:
        target = 9999.0 if direction == "BUY" else 1.0
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="TEST.NS", direction=direction,
        status="open", asset_class="equity", entry_price=entry, quantity=qty,
        notional_inr=entry * qty, stop_loss=stop, target_price=target,
        opened_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(days=days_left),
        mfe_inr=mfe, mae_inr=0.0,
    )
    db.add(t); db.commit()
    return t


def test_trail_closes_when_price_falls_through_the_floor(in_memory_db):
    """Notional 10,000. Peak +300 (3%) -> floor 180. At 101 the position is
    +100, under the floor, so it exits."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_books_the_live_mark_not_the_floor(in_memory_db):
    """Deliberately more conservative than target/stop, which book at the level.
    Live results should come in slightly BELOW simulation, not above."""
    t = _trade(in_memory_db, mfe=300.0)

    PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert t.exit_price == pytest.approx(101.0)
    assert t.realized_pnl_inr == pytest.approx(100.0)


def test_position_above_the_floor_is_left_open(in_memory_db):
    """Peak +300 -> floor 180. At 102.5 the position is +250, still above."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=102.5)

    assert closed is False
    assert t.status == "open"
    assert t.unrealized_pnl_inr == pytest.approx(250.0)


def test_breakeven_tier_catches_the_sub_arm_collapse(in_memory_db):
    """Peak +80 (0.8%) arms breakeven but not the trail. Falling to entry exits
    at 0 instead of riding down to the stop for a full loss."""
    t = _trade(in_memory_db, mfe=80.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=100.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(0.0)


def test_trade_that_never_armed_is_untouched(in_memory_db):
    """Peak +30 (0.3%) is below both thresholds — the hard stop owns it."""
    t = _trade(in_memory_db, mfe=30.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is False
    assert t.status == "open"


def test_never_green_trade_is_untouched(in_memory_db):
    t = _trade(in_memory_db, mfe=-500.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is False
    assert t.status == "open"


def test_null_mfe_is_untouched(in_memory_db):
    """Older trades predate excursion tracking."""
    t = _trade(in_memory_db, mfe=None)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is False
    assert t.status == "open"


def test_target_wins_over_the_trail(in_memory_db):
    """closed_target already captures 83% of its peak — it must keep priority."""
    t = _trade(in_memory_db, mfe=300.0, target=105.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=106.0)

    assert closed is True
    assert t.status == "closed_target"


def test_stop_wins_over_the_trail(in_memory_db):
    """When both fire the stop is the lower price, so booking it is honest."""
    t = _trade(in_memory_db, mfe=300.0, stop=99.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=98.0)

    assert closed is True
    assert t.status == "closed_stop"


def test_trail_beats_the_time_expiry(in_memory_db):
    """The 5-day timer is the largest capture failure in the ledger: 130 trades,
    +35,543 peak, +6 booked. An armed trail must resolve first."""
    t = _trade(in_memory_db, mfe=300.0, days_left=0)
    t.expires_at = datetime.utcnow() - timedelta(seconds=1)
    in_memory_db.commit()

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_works_for_a_short(in_memory_db):
    """mfe_inr is stored as direction-aware P&L, so SELL needs no branching.
    Entry 100, price 99 -> +100 P&L for a short. Peak +300 -> floor 180."""
    t = _trade(in_memory_db, direction="SELL", mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(100.0)


def test_trail_works_for_reverse(in_memory_db):
    """REVERSE is priced as a short by _pnl_inr, so it takes the same path."""
    t = _trade(in_memory_db, direction="REVERSE", mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=99.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_both_tiers_disabled_restores_old_behaviour(in_memory_db, monkeypatch):
    monkeypatch.setattr(ledger_mod, "TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(ledger_mod, "TRAIL_ARM_PCT", 0.0)
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=101.0)

    assert closed is False
    assert t.status == "open"


def test_excursion_still_updates_before_the_trail_check(in_memory_db):
    """A new high must raise the floor on the same tick that observes it."""
    t = _trade(in_memory_db, mfe=300.0)

    closed = PaperTradeLedger(in_memory_db).evaluate_exit(t, current_price=110.0)

    assert closed is False
    assert t.mfe_inr == pytest.approx(1000.0)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_trail_equity_exit.py -v -p no:randomly`
Expected: FAIL — `AttributeError: module 'src.notifier.ledger' has no attribute 'TRAIL_BE_ARM_PCT'`

- [ ] **Step 3: Add the constants and the import**

In `src/notifier/ledger.py`, add to the existing `from src...` import block:

```python
from src.notifier.trail import trail_floor_inr
```

Then add the knobs alongside the other module-level constants (near the other `os.getenv` reads):

```python
# Trailing exit. Levels used to be set once at open and never revised: across
# 374 closed trades the book peaked at +1,13,239 unrealized and booked -16,854.
# closed_target kept 83% of its peak; closed_time kept 0% of +35,543 over 130
# trades. Once a position has run far enough, its floor ratchets up behind it.
#
# BE_ARM/ARM are percentages of notional; KEEP is a percentage of the peak gain.
# Simulated on the closed book at these values: equity -6,529 -> +12,253.
# Set either arm to 0 to disable that tier.
TRAIL_BE_ARM_PCT = float(os.getenv("TRAIL_BE_ARM_PCT", "0.5"))
TRAIL_ARM_PCT = float(os.getenv("TRAIL_ARM_PCT", "1.0"))
TRAIL_KEEP_PCT = float(os.getenv("TRAIL_KEEP_PCT", "60"))
```

- [ ] **Step 4: Insert the trail check into `evaluate_exit`**

In `src/notifier/ledger.py`, between the stop block (ends line 329 with `return True`) and the `# 3. Time expired` block, insert:

```python
        # 3. Trailing exit — the position has given back too much of its peak.
        #    Books at the live mark, not the computed floor: deliberately more
        #    conservative than target/stop, which book at the level.
        floor = trail_floor_inr(
            trade.mfe_inr, trade.notional_inr,
            TRAIL_BE_ARM_PCT, TRAIL_ARM_PCT, TRAIL_KEEP_PCT,
        )
        if floor is not None:
            pnl_now = self._pnl_inr(trade.direction, trade.entry_price,
                                    current_price, trade.quantity)
            if pnl_now <= floor:
                self._close(trade, exit_price=current_price,
                            reason="closed_trail")
                paper_broker.mirror_close(
                    trade, exit_reason=trade.exit_reason or "exit")
                return True
```

Renumber the following comment from `# 3. Time expired` to `# 4. Time expired`, and update the `evaluate_exit` docstring line to read:

```
        Trigger order: target hit -> stop hit -> trail -> time expired.
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_trail_equity_exit.py -v -p no:randomly`
Expected: PASS — 14 passed

- [ ] **Step 6: Run the ledger suite for regressions**

Run: `python -m pytest tests/unit/ -k "ledger or exit" -v -p no:randomly`
Expected: PASS, no new failures.

- [ ] **Step 7: Commit**

```bash
git add src/notifier/ledger.py tests/unit/test_trail_equity_exit.py
git commit -m "feat(ledger): trail the exit floor behind an equity position's peak"
```

---

### Task 3: Wire the trail into the option exit path

Same two tiers, wider thresholds. Option premium moves roughly 80× the underlying's percentage move, so equity thresholds would trigger on noise.

**Files:**
- Modify: `src/options/ledger_helpers.py` (constants near line 75; `evaluate_exit_option` at lines 251-298)
- Test: `tests/unit/test_trail_option_exit.py`

**Interfaces:**
- Consumes: `trail_floor_inr` from Task 1.
- Produces: module constants `OPTION_TRAIL_BE_ARM_PCT`, `OPTION_TRAIL_ARM_PCT`, `OPTION_TRAIL_KEEP_PCT` on `src.options.ledger_helpers`.

- [ ] **Step 1: Write the failing tests**

```python
"""
The trailing exit on the option path.

Live evidence from 2026-08-13: six legs closed by the 15:15 EOD rule had a
combined peak of +20,815 and booked -1,185 — 22,000 of giveback in one session.

    NIFTY-24300-CE   peak +7,060   booked +4,080
    NIFTY-24350-CE   peak +5,045   booked +2,235
    NIFTY-24500-PE   peak +4,415   booked -1,270
    NIFTY-24450-PE   peak +3,490   booked -1,810
    NIFTY-24350-PE   peak   +605   booked -3,565
    NIFTY-24400-CE   peak   +200   booked   -855

The trail sits after the stop and before theta, expiry-minus-1 and EOD.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import evaluate_exit_option


IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _theta_off(monkeypatch):
    """Production disables theta; isolate the trail from it."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.0)


def _ist_today_at(hh, mm):
    """IST wall-clock time on TODAY's date.

    Must stay on today's date, not a hardcoded one: the expiry-day-minus-1 rule
    reads `date.today()` directly and is NOT redirected by pinning `_now_ist`.
    A fixed base date plus a relative `dte` would drift into that rule as the
    real calendar advances, and these tests would start failing on a date
    nobody changed anything on.
    """
    return datetime.combine(date.today(), time(hh, mm), tzinfo=IST)


@pytest.fixture(autouse=True)
def _mid_session(monkeypatch):
    """Pin to 11:00 IST today.

    Without this, expiry-week positions are force-closed after 15:15 IST and
    these tests would pass or fail depending on the time of day the suite runs.
    """
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(11, 0))


@pytest.fixture(autouse=True)
def _option_trail_defaults(monkeypatch):
    monkeypatch.setattr(helpers, "OPTION_TRAIL_BE_ARM_PCT", 5.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_ARM_PCT", 10.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_KEEP_PCT", 50.0)


def _trade(db, *, premium=100.0, qty=100.0, mfe=None, dte=30,
           stop=1.0, target=9999.0):
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="NIFTY-24500-CE", direction="BUY",
        status="open", asset_class="option", entry_price=premium, quantity=qty,
        notional_inr=premium * qty, stop_loss=stop, target_price=target,
        opened_at=datetime.utcnow(),
        option_underlying="NIFTY", option_type="CE", option_strike=24500.0,
        option_expiry=date.today() + timedelta(days=dte),
        mfe_inr=mfe, mae_inr=0.0, current_theta=-5.0,
    )
    db.add(t); db.commit()
    return t


def test_trail_closes_an_option_that_gave_back_its_peak(in_memory_db):
    """Notional 10,000. Peak +3,000 (30%) -> floor 1,500. At premium 110 the
    position is +1,000, under the floor."""
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.exit_price == pytest.approx(110.0)


def test_option_above_the_floor_is_left_open(in_memory_db):
    """Peak +3,000 -> floor 1,500. At premium 120 it is +2,000, still above."""
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=120.0)

    assert closed is False
    assert t.status == "open"


def test_equity_scale_move_does_not_arm_the_option_trail(in_memory_db):
    """1% of notional would arm the equity trail; options need 10%."""
    t = _trade(in_memory_db, mfe=100.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.5)

    assert closed is False
    assert t.status == "open"


def test_option_breakeven_tier_arms_at_five_percent(in_memory_db):
    """Peak +800 (8%) arms breakeven but not the 10% trail."""
    t = _trade(in_memory_db, mfe=800.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.0)

    assert closed is True
    assert t.status == "closed_trail"
    assert t.realized_pnl_inr == pytest.approx(0.0)


def test_target_wins_over_the_option_trail(in_memory_db):
    t = _trade(in_memory_db, mfe=3000.0, target=150.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=160.0)

    assert closed is True
    assert t.status == "closed_target"


def test_stop_wins_over_the_option_trail(in_memory_db):
    t = _trade(in_memory_db, mfe=3000.0, stop=105.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=104.0)

    assert closed is True
    assert t.status == "closed_stop"


def test_trail_beats_the_expiry_minus_one_close(in_memory_db):
    """An armed trail resolves before the terminal-window rule."""
    t = _trade(in_memory_db, mfe=3000.0, dte=1)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_trail_beats_the_eod_close(in_memory_db, monkeypatch):
    """The 08-13 case: expiry week, past 15:15, position off its peak. The
    trail should own the exit rather than the EOD sweep."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(15, 20))
    t = _trade(in_memory_db, mfe=3000.0, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is True
    assert t.status == "closed_trail"


def test_eod_still_fires_when_the_trail_is_not_armed(in_memory_db, monkeypatch):
    """The trail must not shadow the EOD rule for a position that never ran."""
    monkeypatch.setattr(helpers, "_now_ist", lambda: _ist_today_at(15, 20))
    t = _trade(in_memory_db, mfe=100.0, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=99.0)

    assert closed is True
    assert t.status == "closed_eod"


def test_null_mfe_option_is_untouched(in_memory_db):
    """15 option rows predate excursion tracking."""
    t = _trade(in_memory_db, mfe=None)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=90.0)

    assert closed is False
    assert t.status == "open"


def test_option_trail_disabled_with_zero(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "OPTION_TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_ARM_PCT", 0.0)
    t = _trade(in_memory_db, mfe=3000.0)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=110.0)

    assert closed is False
    assert t.status == "open"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_trail_option_exit.py -v -p no:randomly`
Expected: FAIL — `AttributeError: module 'src.options.ledger_helpers' has no attribute 'OPTION_TRAIL_BE_ARM_PCT'`

- [ ] **Step 3: Add the constants and the import**

In `src/options/ledger_helpers.py`, add to the imports:

```python
from src.notifier.trail import trail_floor_inr
```

And after the `OPTION_EOD_CLOSE_TIME_IST` line (~line 76):

```python
# Trailing exit for options. Same two tiers as equity, wider thresholds:
# premium moves roughly 80x the underlying's percentage move, so an equity-scale
# 1% arm would trigger on noise.
#
# On 2026-08-13 six legs closed by the EOD rule had a combined peak of +20,815
# and booked -1,185. Simulated on the closed option book: -10,325 -> +21,184.
# Set either arm to 0 to disable that tier.
OPTION_TRAIL_BE_ARM_PCT = float(os.getenv("OPTION_TRAIL_BE_ARM_PCT", "5"))
OPTION_TRAIL_ARM_PCT = float(os.getenv("OPTION_TRAIL_ARM_PCT", "10"))
OPTION_TRAIL_KEEP_PCT = float(os.getenv("OPTION_TRAIL_KEEP_PCT", "50"))
```

- [ ] **Step 4: Insert the trail check into `evaluate_exit_option`**

In `src/options/ledger_helpers.py`, between the stop block (ends line 263 with `return True`) and the `# 3. Theta burn` block, insert:

```python
    # 3. Trailing exit — the position has given back too much of its peak.
    #    Books at the live premium, not the computed floor.
    floor = trail_floor_inr(
        trade.mfe_inr, trade.notional_inr,
        OPTION_TRAIL_BE_ARM_PCT, OPTION_TRAIL_ARM_PCT, OPTION_TRAIL_KEEP_PCT,
    )
    if floor is not None:
        pnl_now = (current_premium - trade.entry_price) * trade.quantity
        if pnl_now <= floor:
            _close(trade, exit_price=current_premium, reason="closed_trail")
            db.commit()
            paper_broker.mirror_close(
                trade, exit_reason=trade.exit_reason or "exit")
            return True
```

Renumber the following comments: `# 3. Theta burn` → `# 4.`, `# 4. Expiry-day-minus-1` → `# 5.`, `# 5. End-of-day close` → `# 6.`. Update the module docstring line 7-9 and the `evaluate_exit_option` docstring line 227 to read:

```
    Trigger order: target → stop → trail → theta → expiry-day-minus-1 → EOD.
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_trail_option_exit.py -v -p no:randomly`
Expected: PASS — 11 passed

- [ ] **Step 6: Run the option suites for regressions**

Run: `python -m pytest tests/unit/ -k "option" -v -p no:randomly`
Expected: PASS, no new failures. `test_mtm_options_dispatch` is a known pre-existing failure.

- [ ] **Step 7: Commit**

```bash
git add src/options/ledger_helpers.py tests/unit/test_trail_option_exit.py
git commit -m "feat(options): trail the exit floor behind an option position's peak"
```

---

### Task 4: Count `closed_trail` in the performance scorecard

**Files:**
- Modify: `src/analysis/performance_report.py:31-37`
- Test: `tests/unit/test_trail_scorecard.py`

**Interfaces:**
- Consumes: the `"closed_trail"` status from Tasks 2 and 3.
- Produces: nothing downstream.

- [ ] **Step 1: Write the failing test**

```python
"""closed_trail is a rule the strategy follows, so it belongs in the scorecard.

Contrast with closed_manual, closed_model_reset and closed_reverse_bugfix, which
are deliberately excluded — a hand-picked or repair exit says nothing about
whether the strategy works.
"""
from src.analysis.performance_report import CLOSED_STATUSES


def test_closed_trail_counts_towards_the_scorecard():
    assert "closed_trail" in CLOSED_STATUSES


def test_repair_and_manual_exits_stay_excluded():
    assert "closed_manual" not in CLOSED_STATUSES
    assert "closed_model_reset" not in CLOSED_STATUSES
    assert "closed_reverse_bugfix" not in CLOSED_STATUSES
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_trail_scorecard.py -v -p no:randomly`
Expected: FAIL — `assert 'closed_trail' in [...]`

- [ ] **Step 3: Add the status**

In `src/analysis/performance_report.py`, add `"closed_trail",` to the `CLOSED_STATUSES` list after `"closed_eod",`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_trail_scorecard.py -v -p no:randomly`
Expected: PASS — 2 passed

- [ ] **Step 5: Commit**

```bash
git add src/analysis/performance_report.py tests/unit/test_trail_scorecard.py
git commit -m "feat(report): count closed_trail in the strategy scorecard"
```

---

### Task 5: The `position_snapshots` table

Phase-2 groundwork. Nothing reads this yet; it exists so that in ~3 weeks an indicator- or news-confirmed exit can be evaluated against real history instead of intuition.

**Files:**
- Modify: `src/data/database.py` (add the model near `PositionAnalysisResult`, ~line 409)
- Test: `tests/unit/test_position_snapshots_model.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `PositionSnapshot` model on `src.data.database`, columns: `id`, `trade_id`, `ticker`, `snapshot_date` (Date), `captured_at` (DateTime), `rsi`, `macd_histogram`, `sma_50_distance_pct`, `atr_pct`, `volume_trend`, `news_count_24h`, `news_sentiment`, `unrealized_pnl_inr`, `mfe_inr`, `mae_inr`, `days_open`. Task 6 writes rows to it.

- [ ] **Step 1: Write the failing test**

```python
"""
The phase-2 recording table.

Indicator- and news-driven exits cannot be backtested today: the tables that
would carry that history are empty (position_analysis_results 0 rows,
stock_analyses 0, news_articles 0; scan_results holds 90 rows of one-off scans,
not a per-position time series). This table starts accumulating it.

Deliberately NOT position_analysis_results — that table is LLM-shaped (action,
reasoning, updated_conviction) and packing indicator blobs into changes_json
would be a hack.
"""
from datetime import date, datetime

from src.data.database import PositionSnapshot


def test_snapshot_round_trips(in_memory_db):
    s = PositionSnapshot(
        trade_id="t1", ticker="TEST.NS", snapshot_date=date(2026, 8, 13),
        captured_at=datetime(2026, 8, 13, 10, 5),
        rsi=61.2, macd_histogram=1.4, sma_50_distance_pct=3.2,
        atr_pct=1.8, volume_trend="Increasing",
        news_count_24h=2, news_sentiment=0.4,
        unrealized_pnl_inr=250.0, mfe_inr=300.0, mae_inr=-40.0, days_open=2,
    )
    in_memory_db.add(s); in_memory_db.commit()

    got = in_memory_db.query(PositionSnapshot).one()
    assert got.ticker == "TEST.NS"
    assert got.rsi == 61.2
    assert got.days_open == 2


def test_indicator_fields_are_optional(in_memory_db):
    """A ticker yfinance cannot price must still record position state."""
    s = PositionSnapshot(
        trade_id="t2", ticker="ILLIQUID.NS", snapshot_date=date(2026, 8, 13),
        captured_at=datetime(2026, 8, 13, 10, 5),
        unrealized_pnl_inr=-10.0, mfe_inr=0.0, mae_inr=-10.0, days_open=1,
    )
    in_memory_db.add(s); in_memory_db.commit()

    got = in_memory_db.query(PositionSnapshot).filter_by(trade_id="t2").one()
    assert got.rsi is None
    assert got.volume_trend is None
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/unit/test_position_snapshots_model.py -v -p no:randomly`
Expected: FAIL — `ImportError: cannot import name 'PositionSnapshot'`

- [ ] **Step 3: Add the model**

In `src/data/database.py`, after the `PositionAnalysisResult` class:

```python
class PositionSnapshot(Base):
    """Daily indicator + news state for one open position.

    Phase-2 groundwork. Nothing reads this yet — it exists so that an
    indicator- or news-confirmed exit can eventually be backtested. Today that
    is impossible: position_analysis_results, stock_analyses and news_articles
    are all empty, and scan_results holds one-off scans rather than a
    per-position time series.

    One row per (trade_id, snapshot_date), written on the first mark of each
    day by mark_to_market.
    """
    __tablename__ = "position_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(String, index=True)      # soft ref — no cascade
    ticker = Column(String, index=True)
    snapshot_date = Column(Date, index=True)
    captured_at = Column(DateTime, default=datetime.utcnow)

    # Technicals — all nullable; an unpriceable ticker still records position state.
    rsi = Column(Float, nullable=True)
    macd_histogram = Column(Float, nullable=True)
    sma_50_distance_pct = Column(Float, nullable=True)
    atr_pct = Column(Float, nullable=True)
    volume_trend = Column(String, nullable=True)

    # News over the trailing 24h.
    news_count_24h = Column(Integer, nullable=True)
    news_sentiment = Column(Float, nullable=True)

    # Position state at capture time.
    unrealized_pnl_inr = Column(Float, nullable=True)
    mfe_inr = Column(Float, nullable=True)
    mae_inr = Column(Float, nullable=True)
    days_open = Column(Integer, nullable=True)
```

No import change is needed — `Date` is already imported at `src/data/database.py:8`.

- [ ] **Step 4: Run the test to verify it passes**

Run: `python -m pytest tests/unit/test_position_snapshots_model.py -v -p no:randomly`
Expected: PASS — 2 passed

- [ ] **Step 5: Create the table in the live DB**

```bash
python -c "from src.data.database import Base, engine; Base.metadata.create_all(engine); print('ok')"
```

- [ ] **Step 6: Commit**

```bash
git add src/data/database.py tests/unit/test_position_snapshots_model.py
git commit -m "feat(db): add position_snapshots for phase-2 exit research"
```

---

### Task 6: Capture snapshots from `mark_to_market`

Written from inside the existing 5-minute job, on the first mark of each day per trade — **not** a clock-pinned job. Uptime is the binding constraint: `thesis_reeval` is scheduled at 15:45 IST and has run 6 times in the system's life because the machine is usually off by then.

**Files:**
- Create: `src/analysis/position_snapshot.py`
- Modify: `src/notifier/jobs.py` (`mark_to_market_job`, per-trade loop at lines 383-416; summary at line 427)
- Test: `tests/unit/test_position_snapshot_capture.py`

**Interfaces:**
- Consumes: `PositionSnapshot` from Task 5; `get_historical_prices(ticker, period)` from `src.services.market_data_service`; `compute_technical_indicators(df)` from `src.analysis.technical_indicators`.
- Produces: `capture_snapshot(db, trade) -> bool` — returns True if a row was written, False if one already exists for today or the trade is not eligible. Never raises.

- [ ] **Step 1: Write the failing tests**

```python
"""
Daily indicator capture for open positions.

Written from inside mark_to_market rather than a scheduled job: the host
machine is off for much of market hours, which is why thesis_reeval (cron
15:45 IST) has run 6 times in the system's life. A capture that rides the
5-minute job runs whenever anything runs at all.
"""
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

import src.analysis.position_snapshot as snap_mod
from src.analysis.position_snapshot import capture_snapshot
from src.data.database import PaperTrade, PositionSnapshot


@pytest.fixture(autouse=True)
def _clear_ohlc_cache():
    snap_mod._OHLC_CACHE.clear()
    yield
    snap_mod._OHLC_CACHE.clear()


@pytest.fixture
def _fake_ohlc(monkeypatch):
    """60 rows of synthetic OHLCV — enough for the 50-row indicator minimum."""
    def _fetch(ticker, period="6mo"):
        n = 60
        return pd.DataFrame({
            "date": pd.date_range("2026-06-01", periods=n),
            "open": [100.0 + i * 0.1 for i in range(n)],
            "high": [101.0 + i * 0.1 for i in range(n)],
            "low": [99.0 + i * 0.1 for i in range(n)],
            "close": [100.0 + i * 0.1 for i in range(n)],
            "volume": [10000] * n,
        })
    monkeypatch.setattr(snap_mod, "get_historical_prices", _fetch)


def _trade(db, *, trade_id="t1", ticker="TEST.NS", days_ago=2):
    t = PaperTrade(
        trade_id=trade_id, call_id=f"c-{trade_id}", ticker=ticker,
        direction="BUY", status="open", asset_class="equity",
        entry_price=100.0, quantity=100.0, notional_inr=10000.0,
        opened_at=datetime.utcnow() - timedelta(days=days_ago),
        unrealized_pnl_inr=250.0, mfe_inr=300.0, mae_inr=-40.0,
    )
    db.add(t); db.commit()
    return t


def test_capture_writes_one_row(in_memory_db, _fake_ohlc):
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.trade_id == "t1"
    assert row.snapshot_date == date.today()
    assert row.rsi is not None


def test_position_state_is_recorded(in_memory_db, _fake_ohlc):
    t = _trade(in_memory_db, days_ago=3)

    capture_snapshot(in_memory_db, t)

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.unrealized_pnl_inr == pytest.approx(250.0)
    assert row.mfe_inr == pytest.approx(300.0)
    assert row.days_open == 3


def test_second_call_same_day_is_a_no_op(in_memory_db, _fake_ohlc):
    """mark_to_market runs every 5 minutes; capture is once per day per trade."""
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True
    assert capture_snapshot(in_memory_db, t) is False
    assert in_memory_db.query(PositionSnapshot).count() == 1


def test_ohlc_is_cached_per_ticker_per_day(in_memory_db, monkeypatch):
    """Two trades on one ticker must cost one fetch, mirroring options/atr.py."""
    calls = []

    def _fetch(ticker, period="6mo"):
        calls.append(ticker)
        n = 60
        return pd.DataFrame({
            "date": pd.date_range("2026-06-01", periods=n),
            "open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
            "close": [100.0 + i * 0.1 for i in range(n)], "volume": [10000] * n,
        })
    monkeypatch.setattr(snap_mod, "get_historical_prices", _fetch)

    t1 = _trade(in_memory_db, trade_id="t1")
    t2 = _trade(in_memory_db, trade_id="t2")
    capture_snapshot(in_memory_db, t1)
    capture_snapshot(in_memory_db, t2)

    assert calls == ["TEST.NS"]


def test_unpriceable_ticker_still_records_position_state(in_memory_db, monkeypatch):
    """Indicators are best-effort; the position's own numbers are not."""
    monkeypatch.setattr(snap_mod, "get_historical_prices",
                        lambda *a, **k: pd.DataFrame())
    t = _trade(in_memory_db, ticker="ILLIQUID.NS")

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.rsi is None
    assert row.unrealized_pnl_inr == pytest.approx(250.0)


def test_fetch_failure_never_propagates(in_memory_db, monkeypatch):
    """Capture is research instrumentation — it must never break marking."""
    def _boom(*a, **k):
        raise RuntimeError("yfinance down")
    monkeypatch.setattr(snap_mod, "get_historical_prices", _boom)
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.rsi is None


def test_options_are_skipped(in_memory_db, _fake_ohlc):
    """Equity indicators don't describe an option leg."""
    t = _trade(in_memory_db)
    t.asset_class = "option"
    in_memory_db.commit()

    assert capture_snapshot(in_memory_db, t) is False
    assert in_memory_db.query(PositionSnapshot).count() == 0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_position_snapshot_capture.py -v -p no:randomly`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.analysis.position_snapshot'`

- [ ] **Step 3: Write the implementation**

```python
"""
Daily indicator + news capture for open positions.

Phase-2 groundwork for a smarter exit. An indicator- or news-confirmed exit
cannot be backtested today because no per-position history exists:
position_analysis_results, stock_analyses and news_articles are all empty, and
scan_results holds one-off scans. This accumulates the missing series.

Called from mark_to_market rather than a scheduled job. The host machine is off
for much of market hours — thesis_reeval, pinned to 15:45 IST, has run 6 times
in the system's life. Riding the 5-minute job means capture happens whenever
anything happens at all.

Best-effort by construction: this is research instrumentation, and it must never
break position marking. Every failure degrades to a row with null indicators.
"""
import logging
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from src.analysis.technical_indicators import compute_technical_indicators
from src.data.database import PaperTrade, PositionSnapshot
from src.services.market_data_service import get_historical_prices


logger = logging.getLogger(__name__)

# OHLC per (ticker, day). Daily candles don't move intraday and mark_to_market
# runs every 5 minutes, so without this each ticker would be fetched ~75 times
# a session. Mirrors the per-day cache in src/options/atr.py.
_OHLC_CACHE: dict[tuple[str, date], Optional[dict]] = {}


def _indicators_for(ticker: str) -> Optional[dict]:
    """Indicator dict for `ticker`, or None if unavailable. Never raises."""
    key = (ticker, date.today())
    if key in _OHLC_CACHE:
        return _OHLC_CACHE[key]

    result: Optional[dict] = None
    try:
        df = get_historical_prices(ticker, period="6mo")
        if df is not None and not df.empty:
            computed = compute_technical_indicators(df)
            if "error" not in computed:
                result = computed
    except Exception as e:
        logger.warning("[snapshot] indicators unavailable for %s: %s", ticker, e)

    _OHLC_CACHE[key] = result
    return result


def capture_snapshot(db: Session, trade: PaperTrade) -> bool:
    """
    Record today's indicator and position state for one open trade.

    Returns True if a row was written, False if the trade is ineligible or a
    row already exists for today. Never raises.
    """
    if trade.asset_class == "option":
        return False

    today = date.today()
    existing = (db.query(PositionSnapshot)
                  .filter_by(trade_id=trade.trade_id, snapshot_date=today)
                  .first())
    if existing is not None:
        return False

    ind = _indicators_for(trade.ticker) or {}

    sma_50 = ind.get("sma_50")
    price = trade.current_price or trade.entry_price
    sma_dist = None
    if sma_50 and price:
        sma_dist = round(100.0 * (price - sma_50) / sma_50, 2)

    atr = ind.get("atr")
    atr_pct = round(100.0 * atr / price, 2) if atr and price else None

    days_open = None
    if trade.opened_at is not None:
        days_open = (datetime.utcnow() - trade.opened_at).days

    db.add(PositionSnapshot(
        trade_id=trade.trade_id,
        ticker=trade.ticker,
        snapshot_date=today,
        captured_at=datetime.utcnow(),
        rsi=ind.get("rsi"),
        macd_histogram=ind.get("macd_histogram"),
        sma_50_distance_pct=sma_dist,
        atr_pct=atr_pct,
        # NB: the indicator dict's key is "volume_trend", not "trend" — using
        # the wrong key here writes NULL forever and the gap is invisible.
        volume_trend=ind.get("volume_trend"),
        news_count_24h=None,      # wired when the news series exists
        news_sentiment=None,
        unrealized_pnl_inr=trade.unrealized_pnl_inr,
        mfe_inr=trade.mfe_inr,
        mae_inr=trade.mae_inr,
        days_open=days_open,
    ))
    db.commit()
    return True
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_position_snapshot_capture.py -v -p no:randomly`
Expected: PASS — 7 passed

- [ ] **Step 5: Wire it into `mark_to_market_job`**

In `src/notifier/jobs.py`, add the import:

```python
from src.analysis.position_snapshot import capture_snapshot
```

Add a counter next to `skipped = 0` (line 378):

```python
    snapshotted = 0
```

Inside the per-trade `try`, immediately after the `triggered = ...` / `if triggered:` block completes (after line 413's `marked += 1`), add:

```python
                # Phase-2 research capture. Best-effort, once per day per trade.
                try:
                    if capture_snapshot(db, trade):
                        snapshotted += 1
                except Exception as e:
                    logger.warning(
                        "[mtm] snapshot failed for %s: %s", trade.trade_id, e)
```

Update the summary line (427):

```python
        run.summary = (f"{closed} closed, {marked} marked, {skipped} skipped, "
                       f"{snapshotted} snapshotted")
```

- [ ] **Step 6: Run the mark-to-market tests**

Run: `python -m pytest tests/unit/ -k "mtm or mark_to_market" -v -p no:randomly`
Expected: PASS, no new failures. `test_mtm_options_dispatch` is a known pre-existing failure.

- [ ] **Step 7: Commit**

```bash
git add src/analysis/position_snapshot.py src/notifier/jobs.py tests/unit/test_position_snapshot_capture.py
git commit -m "feat(analysis): capture daily indicator state for open positions"
```

---

### Task 7: Full-suite verification and env documentation

**Files:**
- Modify: `.env` (gitignored — not committed)
- Test: whole suite

**Interfaces:**
- Consumes: everything above.
- Produces: nothing.

- [ ] **Step 1: Run the full suite**

Run: `python -m pytest tests/ -q -p no:randomly`
Expected: **872 passed, 7 failed, 4 skipped** — 823 baseline + 49 new (13 + 14 + 11 + 2 + 2 + 7). The 7 failures must be exactly the pre-existing set listed in Global Constraints. Any other failure is a regression: fix it before continuing.

- [ ] **Step 2: Verify the deployment impact against the live book**

```bash
python -c "
import sqlite3
from src.notifier.trail import trail_floor_inr
c = sqlite3.connect('paper_live.db')
q = '''select ticker, asset_class, notional_inr, mfe_inr, unrealized_pnl_inr
       from paper_trades where status=\"open\" and mfe_inr is not null'''
P = {'equity': (0.5, 1.0, 60.0), 'option': (5.0, 10.0, 50.0)}
fire = []
for tk, ac, notional, mfe, pnl in c.execute(q):
    floor = trail_floor_inr(mfe, notional, *P[ac])
    if floor is not None and (pnl or 0) <= floor:
        fire.append((tk, round(pnl or 0)))
print(f'would close on first mark: {len(fire)}')
print(f'booking: {sum(f[1] for f in fire):,}')
"
```

Expected: a modest count booking a small net figure. Measured on 2026-08-13 the answer was 18 positions for +425. The book has moved since, so the numbers will differ — what matters is that no single position books a large fabricated gain. If one does, stop: it means the floor is being applied to a position whose `mfe_inr` is stale or wrong.

- [ ] **Step 3: Add the knobs to `.env`**

```
# Trailing exit — levels ratchet up behind a position's peak instead of being
# fixed at open. Across 374 closed trades the book peaked at +1,13,239
# unrealized and booked -16,854; closed_target kept 83% of its peak, every
# other exit path kept ~nothing. Set an arm to 0 to disable that tier.
TRAIL_BE_ARM_PCT=0.5
TRAIL_ARM_PCT=1.0
TRAIL_KEEP_PCT=60
# Options need wider thresholds — premium moves ~80x the underlying's % move.
OPTION_TRAIL_BE_ARM_PCT=5
OPTION_TRAIL_ARM_PCT=10
OPTION_TRAIL_KEEP_PCT=50
```

- [ ] **Step 4: Restart the server with the market closed**

The trail closes eligible positions on its first mark. Restart outside 09:15-15:30 IST so the first application happens against settled prices.

- [ ] **Step 5: Verify after the first live session**

```bash
python -c "
import sqlite3
c = sqlite3.connect('paper_live.db')
print('--- closed_trail: peak vs booked ---')
for r in c.execute('''select ticker, round(mfe_inr), round(realized_pnl_inr)
                      from paper_trades where status=\"closed_trail\"'''):
    print(' ', r)
print()
for r in c.execute('''select status, count(*), round(sum(realized_pnl_inr))
                      from paper_trades where closed_at >= date(\"now\")
                      group by 1'''):
    print(' ', r)
"
```

Expected: `closed_trail` rows where booked P&L is close to `KEEP%` of peak. Booked figures far below the floor mean the 5-minute mark interval is too coarse for how fast those positions move — worth knowing, and an argument for a tighter mark cadence rather than a different trail.

---

## Rollback

Set all six knobs to `0` and restart. The trail stops arming; `evaluate_exit` and `evaluate_exit_option` fall back to exactly their previous behaviour. No data migration is needed — `closed_trail` rows stay in the ledger as a record of what fired.

## Deliberately not in this plan

- **Partial booking / scaling out.** Needs a schema migration for partial exits, plus changes to the broker mirror and the performance report's per-trade accounting.
- **ATR-scaled trail widths.** The better long-run answer — a flat 1% is loose on a large-cap and tight on a small-cap — but it ships unvalidated. `src/options/atr.py` and `technical_indicators.py` already provide the inputs when it is measured.
- **The 5-day timer.** Still the single largest capture failure (130 trades, +35,543 peak, +6 booked) and still a blind market-price close. The trail rescues much of it incidentally, since armed positions now exit before the timer fires. Revisit after a few sessions of `closed_trail` data.
- **Indicator- or news-driven exits.** Task 6 starts accumulating the history; the decision waits ~3 weeks for enough of it to backtest against.
