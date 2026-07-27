# Value-capped Sizing + Tighter Stop/Target Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Size every equity paper trade at a fixed ₹10k / 50-share cap, clamp stop/target to a tight band, shrink the approval cash-gate reservation to match, and provide a one-time script to flatten the legacy book.

**Architecture:** All sizing/level logic lives in `src/notifier/ledger.py` (`PaperTradeLedger.open_trade`). Sizing switches from risk-based to value-capped; a new clamp step tightens levels after the existing orient/repair steps. The approval cash gate in `src/options/approval.py` reserves the new per-trade max instead of the old ₹2L notional. A thin script realises open positions using a new ledger method with a scorecard-excluded status.

**Tech Stack:** Python 3.14, pytest, SQLAlchemy. Tests use the `in_memory_db` fixture, `monkeypatch` on module-level constants, and stub out `paper_broker.mirror_open/mirror_close`.

## Global Constraints

- **Scope: equity only.** Do not touch option/MCX sizing (`src/options/ledger_helpers.py`, `compute_option_levels`) or MF.
- **New trades only.** Legacy open trades are closed by the realise script, never resized.
- New env knobs (exact names/defaults): `LEDGER_MAX_TRADE_VALUE_INR=10000`, `LEDGER_MAX_QTY=50`, `LEDGER_MAX_STOP_PCT=0.03`, `LEDGER_MIN_STOP_PCT=0.01`, `LEDGER_MAX_TARGET_PCT=0.06`.
- Leave `MAX_NOTIONAL_INR`, `RISK_PER_TRADE_INR`, `TRADE_SIZE_INR` **defined** in `ledger.py` (still imported/monkeypatched elsewhere); just stop using them for sizing/gating.
- Realise status string is `closed_model_reset` — deliberately **absent** from `performance_report.CLOSED_STATUSES` so it is excluded from the scorecard.
- Follow existing test conventions: monkeypatch `ledgermod.<CONST>` and stub `ledgermod.paper_broker.mirror_*`.

---

### Task 1: Value-capped equity sizing

**Files:**
- Modify: `src/notifier/ledger.py` (add constants near line 47; replace `_risk_based_quantity` usage at line 173; remove the `_risk_based_quantity` function at lines 52-67)
- Create: `tests/unit/test_ledger_value_sizing.py`
- Delete: `tests/unit/test_ledger_risk_sizing.py` (asserts the removed risk-based behavior)
- Modify: `tests/unit/test_ledger.py:39-58` (remove `_risk_based_quantity` reference)
- Modify: `tests/unit/test_excursion_and_r.py:10-33` (new expected qty)

**Interfaces:**
- Produces: `_value_capped_quantity(entry: float) -> int` — returns `min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / entry))`, or `0` when one share exceeds the value cap or `entry <= 0`. Module constants `MAX_TRADE_VALUE_INR: float`, `MAX_QTY: int`.
- `open_trade` now returns `None` when `_value_capped_quantity(...)` is `0`.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_ledger_value_sizing.py`:

```python
"""Value-capped position sizing in PaperTradeLedger.open_trade."""
import src.notifier.ledger as ledgermod
from src.data.database import BrainCall
from src.notifier.ledger import PaperTradeLedger, _value_capped_quantity


def _call(db, call_id="c1", direction="BUY", stop_loss=95.0, target_price=115.0):
    bc = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker="RELIANCE.NS",
        direction=direction, tier_depth=1, tier_conflict="Confirmed",
        conviction=0.9, hour_bucket=9, stop_loss=stop_loss,
        target_price=target_price, asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


def test_value_capped_quantity_qty_cap_binds():
    # ₹50 share: floor(10000/50)=200, capped by MAX_QTY=50
    assert _value_capped_quantity(50.0) == 50


def test_value_capped_quantity_value_cap_binds():
    # ₹502 share: floor(10000/502)=19 (< 50) -> 19
    assert _value_capped_quantity(502.0) == 19


def test_value_capped_quantity_boundary_exactly_50():
    # ₹200 share: floor(10000/200)=50 == MAX_QTY
    assert _value_capped_quantity(200.0) == 50


def test_value_capped_quantity_skips_over_budget():
    # one share already > ₹10k -> 0 (caller skips)
    assert _value_capped_quantity(12000.0) == 0
    assert _value_capped_quantity(0.0) == 0


def test_open_trade_sizes_by_value(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    call = _call(db, stop_loss=480.0, target_price=520.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=502.0)
    assert t.quantity == 19
    assert t.notional_inr == 19 * 502.0


def test_open_trade_skips_when_one_share_over_budget(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    call = _call(db, stop_loss=11500.0, target_price=13000.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=12000.0)
    assert t is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_ledger_value_sizing.py -v`
Expected: FAIL — `ImportError: cannot import name '_value_capped_quantity'`.

- [ ] **Step 3: Add constants and the sizing function in `src/notifier/ledger.py`**

Add after the `MAX_NOTIONAL_INR` block (after line 49):

```python
# Value-capped sizing (replaces risk-based sizing for equity): each equity
# trade buys min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / price)) whole shares, so
# no position exceeds MAX_TRADE_VALUE_INR of notional. Decouples size from the
# stop distance and from the arbitrary share price.
MAX_TRADE_VALUE_INR = float(os.getenv("LEDGER_MAX_TRADE_VALUE_INR", "10000"))
MAX_QTY = int(os.getenv("LEDGER_MAX_QTY", "50"))


def _value_capped_quantity(entry: float) -> int:
    """Whole shares: min(MAX_QTY, floor(MAX_TRADE_VALUE_INR / entry)).

    Returns 0 when entry <= 0 or one share already exceeds MAX_TRADE_VALUE_INR;
    the caller (open_trade) treats 0 as "skip this trade".
    """
    if entry <= 0:
        return 0
    return min(MAX_QTY, int(MAX_TRADE_VALUE_INR // entry))
```

- [ ] **Step 4: Delete the old `_risk_based_quantity` function**

Remove the whole function at `src/notifier/ledger.py:52-67` (the `def _risk_based_quantity(...)` through `return qty`).

- [ ] **Step 5: Rewire `open_trade` sizing**

In `src/notifier/ledger.py`, replace the sizing line (was line 173) and its comment:

```python
        # Size by risk now that the stop is finalized: equal rupee risk per trade.
        quantity = _risk_based_quantity(current_price, stop_loss)
        notional = quantity * current_price
```

with:

```python
        # Value-capped sizing: fixed ₹ ceiling per trade, whole shares.
        quantity = _value_capped_quantity(current_price)
        if quantity <= 0:
            logger.info(
                "[ledger] skip %s — 1 share > max trade value (price=%.2f)",
                call.ticker, current_price,
            )
            return None
        notional = quantity * current_price
```

- [ ] **Step 6: Run the new tests to verify they pass**

Run: `python -m pytest tests/unit/test_ledger_value_sizing.py -v`
Expected: PASS (6 passed).

- [ ] **Step 7: Delete the obsolete risk-sizing test file**

Run: `git rm tests/unit/test_ledger_risk_sizing.py`

- [ ] **Step 8: Fix the two collateral tests**

In `tests/unit/test_ledger.py`, replace the body of `test_open_trade_creates_paper_trade_row` (lines 39-58) with:

```python
def test_open_trade_creates_paper_trade_row(in_memory_db):
    call = _seed_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    trade = ledger.open_trade(call, current_price=3800.0)

    assert trade.call_id == "c1"
    assert trade.ticker == "TCS.NS"
    assert trade.direction == "BUY"
    assert trade.entry_price == 3800.0
    # Value-capped sizing: floor(10000/3800)=2 shares, notional = 2 * 3800.
    assert trade.quantity == 2
    assert trade.notional_inr == pytest.approx(2 * 3800.0, rel=1e-9)
    assert trade.tier == 1
    assert trade.conflict_bucket == "Confirmed"
    assert trade.sector == "IT"
    assert trade.status == "open"
```

In `tests/unit/test_excursion_and_r.py`, replace lines 14-33 (drop the now-inert `RISK_PER_TRADE_INR`/`MAX_NOTIONAL_INR` monkeypatches and use the new qty):

```python
    bc = BrainCall(call_id="c1", article_id="a1", ticker="X.NS", direction="BUY",
                   tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
                   hour_bucket=9, stop_loss=90.0, target_price=130.0,
                   asset_class="equity")
    db.add(bc); db.commit()

    ledger = PaperTradeLedger(db)
    t = ledger.open_trade(bc, current_price=100.0)  # floor(10000/100)=100, cap 50
    assert t.quantity == 50

    # favorable move to 108 (no exit; target is 130): MFE = (108-100)*50 = 400
    assert ledger.evaluate_exit(t, current_price=108.0) is False
    # adverse move to 95 (no exit; stop is 90): MAE = (95-100)*50 = -250
    assert ledger.evaluate_exit(t, current_price=95.0) is False

    assert t.mfe_inr == 400.0
    assert t.mae_inr == -250.0
```

- [ ] **Step 9: Run the full ledger-related suite**

Run: `python -m pytest tests/unit/test_ledger.py tests/unit/test_ledger_value_sizing.py tests/unit/test_excursion_and_r.py -v`
Expected: PASS (all).

- [ ] **Step 10: Commit**

```bash
git add src/notifier/ledger.py tests/unit/test_ledger_value_sizing.py tests/unit/test_ledger.py tests/unit/test_excursion_and_r.py
git rm tests/unit/test_ledger_risk_sizing.py
git commit -m "feat(ledger): value-capped equity sizing (₹10k/50-share)"
```

---

### Task 2: Stop/target clamp

**Files:**
- Modify: `src/notifier/ledger.py` (add constants; add `_clamp_levels`; wire into `open_trade` after `_ensure_oriented_levels`)
- Create: `tests/unit/test_ledger_clamp_levels.py`
- Modify: `tests/unit/test_excursion_and_r.py:10-16` (add wide-clamp monkeypatches so the excursion test stays isolated from the clamp)

**Interfaces:**
- Consumes: `open_trade` levels produced by `_ensure_oriented_levels` (both present, correct side of fill for BUY/SELL).
- Produces: `_clamp_levels(direction: str, fill: float, stop_loss: float | None, target_price: float | None) -> tuple[float | None, float | None]`. Constants `MAX_STOP_PCT`, `MIN_STOP_PCT`, `MAX_TARGET_PCT`.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_ledger_clamp_levels.py`:

```python
"""Stop/target clamp: cap width off the fill, keep tighter brain levels."""
import pytest

from src.notifier.ledger import _clamp_levels


def test_buy_wide_stop_clamps_to_max():
    # fill 500, stop 460 (-8%) clamps to -3% -> 485
    stop, target = _clamp_levels("BUY", 500.0, 460.0, 550.0)
    assert stop == pytest.approx(485.0)   # 500 * (1 - 0.03)


def test_buy_wide_target_clamps_to_max():
    # fill 500, target 550 (+10%) clamps to +6% -> 530
    stop, target = _clamp_levels("BUY", 500.0, 460.0, 550.0)
    assert target == pytest.approx(530.0)  # 500 * (1 + 0.06)


def test_buy_tighter_levels_pass_through():
    # stop 490 (-2%) and target 510 (+2%) are within caps -> unchanged
    stop, target = _clamp_levels("BUY", 500.0, 490.0, 510.0)
    assert stop == pytest.approx(490.0)
    assert target == pytest.approx(510.0)


def test_buy_sub_min_stop_floored():
    # stop 499 (-0.2%) is below the 1% floor -> pushed to -1% -> 495
    stop, _ = _clamp_levels("BUY", 500.0, 499.0, 520.0)
    assert stop == pytest.approx(495.0)   # 500 * (1 - 0.01)


def test_sell_orientation_mirrored():
    # SELL: stop above fill, target below. fill 500, stop 560 (+12%) -> +3% = 515;
    # target 450 (-10%) -> -6% = 470
    stop, target = _clamp_levels("SELL", 500.0, 560.0, 450.0)
    assert stop == pytest.approx(515.0)
    assert target == pytest.approx(470.0)


def test_reverse_direction_untouched():
    stop, target = _clamp_levels("REVERSE", 500.0, 460.0, 550.0)
    assert stop == 460.0 and target == 550.0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_ledger_clamp_levels.py -v`
Expected: FAIL — `ImportError: cannot import name '_clamp_levels'`.

- [ ] **Step 3: Add constants and `_clamp_levels` in `src/notifier/ledger.py`**

Add near the repair-band constants (after `REPAIR_TARGET_PCT`, ~line 72):

```python
# Level clamp: cap how wide a stop/target may sit off the ACTUAL fill. Tighter
# brain levels pass through untouched; wider ones are pulled in. A minimum stop
# distance guards against near-zero stops that instant-close. Each side clamps
# independently, so risk:reward may drift from 1:2 — intended.
MAX_STOP_PCT = float(os.getenv("LEDGER_MAX_STOP_PCT", "0.03"))
MIN_STOP_PCT = float(os.getenv("LEDGER_MIN_STOP_PCT", "0.01"))
MAX_TARGET_PCT = float(os.getenv("LEDGER_MAX_TARGET_PCT", "0.06"))


def _clamp_levels(
    direction: str, fill: Optional[float],
    stop_loss: Optional[float], target_price: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """Clamp stop/target distance off `fill` for BUY/SELL trades.

    Stop distance is bounded to [MIN_STOP_PCT, MAX_STOP_PCT]; target distance is
    capped at MAX_TARGET_PCT. Levels are re-derived on the correct side of the
    fill for the direction. Non-BUY/SELL directions (REVERSE) are returned
    unchanged — they do not auto-exit on price.
    """
    if direction not in ("BUY", "SELL") or fill is None or fill <= 0:
        return stop_loss, target_price
    if stop_loss is not None:
        dist = max(MIN_STOP_PCT, min(abs(fill - stop_loss) / fill, MAX_STOP_PCT))
        stop_loss = fill * (1 - dist) if direction == "BUY" else fill * (1 + dist)
    if target_price is not None:
        dist = min(abs(target_price - fill) / fill, MAX_TARGET_PCT)
        target_price = fill * (1 + dist) if direction == "BUY" else fill * (1 - dist)
    return stop_loss, target_price
```

- [ ] **Step 4: Wire the clamp into `open_trade`**

In `src/notifier/ledger.py`, immediately after the `_ensure_oriented_levels(...)` call (currently lines 169-171), add:

```python
        # Clamp exit levels to a tight band off the fill (keeps tighter levels).
        stop_loss, target_price = _clamp_levels(
            call.direction, current_price, stop_loss, target_price,
        )
```

- [ ] **Step 5: Run the clamp tests to verify they pass**

Run: `python -m pytest tests/unit/test_ledger_clamp_levels.py -v`
Expected: PASS (6 passed).

- [ ] **Step 6: Keep the excursion test isolated from the clamp**

The excursion test (`test_evaluate_exit_tracks_mfe_and_mae`) relies on stop=90/target=130 off a fill of 100 (wide). With clamp defaults those become 97/106 and the +108 probe would target-close. Add wide-clamp monkeypatches at the top of that test (after the `mirror_*` stubs, ~line 13):

```python
    monkeypatch.setattr(ledgermod, "MAX_STOP_PCT", 0.99)
    monkeypatch.setattr(ledgermod, "MIN_STOP_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "MAX_TARGET_PCT", 0.99)
```

- [ ] **Step 7: Run the excursion + clamp suite**

Run: `python -m pytest tests/unit/test_excursion_and_r.py tests/unit/test_ledger_clamp_levels.py tests/unit/test_orient_levels.py -v`
Expected: PASS (all).

- [ ] **Step 8: Commit**

```bash
git add src/notifier/ledger.py tests/unit/test_ledger_clamp_levels.py tests/unit/test_excursion_and_r.py
git commit -m "feat(ledger): clamp stop/target to tight band off fill"
```

---

### Task 3: Shrink the approval cash-gate reservation

**Files:**
- Modify: `src/options/approval.py` (import `MAX_TRADE_VALUE_INR`; use it at line 104)
- Modify: `tests/unit/test_approval_service.py` (4 monkeypatch renames at lines 234, 254, 273, 291; add one new test)

**Interfaces:**
- Consumes: `MAX_TRADE_VALUE_INR` from `src.notifier.ledger` (Task 1).
- Produces: cash gate now reserves `MAX_TRADE_VALUE_INR` per incoming trade instead of `MAX_NOTIONAL_INR`.

- [ ] **Step 1: Write the failing test**

Add to `tests/unit/test_approval_service.py` (after the existing cash-gate tests):

```python
def test_book_holds_many_small_trades_with_10k_reservation(in_memory_db, monkeypatch):
    """With a ₹10k reservation, ₹10L capital admits new trades well past 8 open."""
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_NEW_TRADES_PER_DAY", 0)      # daily cap off
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 10_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    old = datetime(2020, 1, 1)
    for i in range(20):  # 20 open x ₹10k = ₹2L deployed, far below capital
        _seed_open_trade(db, i, 10_000.0, old)
    db.commit()

    call = _make_equity_call(db, call_id="cnew", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is True and res.trade_id
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest tests/unit/test_approval_service.py::test_book_holds_many_small_trades_with_10k_reservation -v`
Expected: FAIL — `AttributeError: <module 'src.options.approval'> does not have the attribute 'MAX_TRADE_VALUE_INR'`.

- [ ] **Step 3: Update the import in `src/options/approval.py`**

Change lines 11-13:

```python
from src.notifier.ledger import (
    PaperTradeLedger, STARTING_CAPITAL_INR, MAX_NOTIONAL_INR,
)
```

to:

```python
from src.notifier.ledger import (
    PaperTradeLedger, STARTING_CAPITAL_INR, MAX_TRADE_VALUE_INR,
)
```

- [ ] **Step 4: Update the cash-gate reservation**

In `src/options/approval.py`, change the gate (line 102-105):

```python
    # Portfolio cash gate — never deploy more than capital. Reserve one
    # max-notional slot so the incoming trade can't push total past capital.
    if invested_inr(db) + MAX_NOTIONAL_INR > CAPITAL_INR:
        return ApprovalResult(False, "capital fully deployed (cash cap)")
```

to:

```python
    # Portfolio cash gate — never deploy more than capital. Reserve one
    # max-trade-value slot so the incoming trade can't push total past capital.
    if invested_inr(db) + MAX_TRADE_VALUE_INR > CAPITAL_INR:
        return ApprovalResult(False, "capital fully deployed (cash cap)")
```

- [ ] **Step 5: Rename the 4 monkeypatches in the existing cash-gate tests**

In `tests/unit/test_approval_service.py`, at lines 234, 254, 273, 291, change each:

```python
    monkeypatch.setattr(approval, "MAX_NOTIONAL_INR", 50_000.0)
```

to:

```python
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 50_000.0)
```

- [ ] **Step 6: Run the approval suite**

Run: `python -m pytest tests/unit/test_approval_service.py -v`
Expected: PASS (all, including the new test).

- [ ] **Step 7: Commit**

```bash
git add src/options/approval.py tests/unit/test_approval_service.py
git commit -m "feat(approval): reserve per-trade max value in cash gate (unblocks book)"
```

---

### Task 4: Realise open positions (one-time)

**Files:**
- Modify: `src/notifier/ledger.py` (add `close_for_model_reset` near `close_for_reverse`, ~line 264)
- Create: `scripts/realise_open_positions.py`
- Create: `tests/unit/test_model_reset.py`

**Interfaces:**
- Consumes: `PaperTradeLedger._close` (existing), `paper_broker.mirror_close` (existing).
- Produces: `PaperTradeLedger.close_for_model_reset(trade: PaperTrade, current_price: float) -> None`, writing `status = exit_reason = "closed_model_reset"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_model_reset.py`:

```python
"""One-time model-reset close: flatten the book, excluded from the scorecard."""
from datetime import datetime

import src.notifier.ledger as ledgermod
from src.data.database import PaperTrade
from src.notifier.ledger import PaperTradeLedger


def test_close_for_model_reset_books_pnl_and_is_idempotent(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_close", lambda *a, **k: None)
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="X.NS", direction="BUY",
        status="open", asset_class="equity", entry_price=100.0,
        quantity=10, notional_inr=1000.0, opened_at=datetime.utcnow(),
    )
    db.add(t); db.commit()

    PaperTradeLedger(db).close_for_model_reset(t, current_price=110.0)
    assert t.status == "closed_model_reset"
    assert t.exit_reason == "closed_model_reset"
    assert t.realized_pnl_inr == 100.0  # (110-100)*10

    # second call is a no-op (not open anymore)
    PaperTradeLedger(db).close_for_model_reset(t, current_price=200.0)
    assert t.realized_pnl_inr == 100.0


def test_model_reset_status_excluded_from_scorecard():
    from src.analysis.performance_report import CLOSED_STATUSES
    assert "closed_model_reset" not in CLOSED_STATUSES
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_model_reset.py -v`
Expected: FAIL — `AttributeError: 'PaperTradeLedger' object has no attribute 'close_for_model_reset'`.

- [ ] **Step 3: Add `close_for_model_reset` in `src/notifier/ledger.py`**

Add directly after `close_for_reverse` (after line 269):

```python
    def close_for_model_reset(self, trade: PaperTrade, current_price: float) -> None:
        """Flatten a trade for a one-time sizing-model reset.

        Uses status/reason "closed_model_reset", which is intentionally NOT in
        performance_report.CLOSED_STATUSES, so these closes are excluded from the
        strategy scorecard.
        """
        if trade.status != "open":
            return
        self._close(trade, exit_price=current_price, reason="closed_model_reset")
        paper_broker.mirror_close(trade, exit_reason="model_reset")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_model_reset.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Create the realise script**

Create `scripts/realise_open_positions.py`:

```python
"""One-time: flatten all open EQUITY paper trades for the sizing-model reset.

Closes each open equity trade at its current price via
PaperTradeLedger.close_for_model_reset (status "closed_model_reset", excluded
from the scorecard). Idempotent — re-running is a no-op once nothing is open.
Non-equity open trades are left untouched and reported.

Usage:  python -m scripts.realise_open_positions
"""
from src.data.database import PaperTrade, SessionLocal
from src.notifier.ledger import PaperTradeLedger
from src.notifier.price_fetcher import get_close_price


def main() -> None:
    db = SessionLocal()
    try:
        ledger = PaperTradeLedger(db)
        open_trades = db.query(PaperTrade).filter_by(status="open").all()
        closed = 0
        for t in open_trades:
            if (t.asset_class or "equity") != "equity":
                print(f"SKIP {t.ticker}: non-equity ({t.asset_class}) — close manually")
                continue
            price = get_close_price(t.ticker)
            if price is None or price <= 0:
                print(f"SKIP {t.ticker}: no price")
                continue
            ledger.close_for_model_reset(t, price)
            print(f"CLOSED {t.ticker} @ {price:.2f}  pnl={t.realized_pnl_inr:.0f}")
            closed += 1
        print(f"done: {closed} closed, {len(open_trades) - closed} skipped")
    finally:
        db.close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 6: Smoke-check the script imports cleanly (no DB writes)**

Run: `python -c "import scripts.realise_open_positions as m; print(bool(m.main))"`
Expected: prints `True` with no import error. (Do NOT run `main()` here — that flattens the live book; running it is a deliberate rollout step, see below.)

- [ ] **Step 7: Commit**

```bash
git add src/notifier/ledger.py scripts/realise_open_positions.py tests/unit/test_model_reset.py
git commit -m "feat(ledger): one-time realise script for sizing-model reset"
```

---

## Final verification

- [ ] **Run the full unit suite**

Run: `python -m pytest tests/unit -q`
Expected: PASS (no failures; the deleted `test_ledger_risk_sizing.py` is gone, all sizing/clamp/approval/reset tests green).

## Rollout (manual, after merge — not a code step)

1. Merge the branch.
2. Flatten the legacy book once: `python -m scripts.realise_open_positions`
   (books ~−₹4,780, frees ~₹984k; excluded from the scorecard).
3. New trades then open under value-capped sizing + clamped levels automatically
   on the next `instant_emit` → `auto_approve` cycle, and the ₹10k reservation
   lets the book hold ~100 positions.

## Self-review notes

- **Spec coverage:** value-capped sizing → Task 1; stop/target clamp → Task 2; cash-gate reservation shrink → Task 3; realise open positions → Task 4; config knobs → Tasks 1-2; scorecard exclusion → Task 4. All spec sections covered.
- **Out of scope confirmed untouched:** options/MCX sizing, `proactive_scan` token fix.
- **Collateral tests** (`test_ledger.py`, `test_excursion_and_r.py`, `test_approval_service.py`) are updated in the task that breaks them, keeping the suite green after every task.
