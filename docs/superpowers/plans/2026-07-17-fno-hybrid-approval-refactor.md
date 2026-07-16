# F&O Hybrid-Approval Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refocus the paper-trading system on stocks + index options + MCX commodities by (A) removing mutual funds, (B) making every open option/commodity trade auto-exit at its *stored* expected price, and (C) adding a human-in-the-loop "propose → approve → open" flow with a global cap of 10 open trades.

**Architecture:** Three independent phases, each independently testable and committable. Phase A is a pure removal. Phase B is a one-function correctness fix. Phase C introduces a `TradeProposal` table that sits between the signal emitters (which today auto-open) and the ledger openers (which now run only on approval), surfaced through new FastAPI JSON endpoints and a React approval panel.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy (SQLite dev), APScheduler, pytest; React + Vite + axios frontend. LLM base is now Gemini (already switched in `src/ai/llm_provider.py`). Broker data stays on Upstox.

## Global Constraints

- **Broker unchanged:** stay on Upstox (`src/broker/upstox_client.py`); do not add Zerodha/Kite.
- **Never send real emails in tests:** the `_block_real_emails` autouse fixture in `tests/conftest.py` already no-ops `send_html_email`; do not bypass it.
- **DB tests use `in_memory_db`** fixture (in-memory SQLite, `StaticPool`); jobs are tested by monkeypatching `SessionLocal` to return the in-memory session (existing pattern — see `tests/unit/test_proactive_job.py`).
- **`asset_class` vocabulary after this work:** `"equity"`, `"option"`, `"commodity"`. `"mf"` is removed from all active code paths.
- **Global open-trade cap:** `MAX_OPEN_TRADES` env var, default `10`. Enforced at approval time.
- **No futures / no single-stock F&O.** Tradeable positions are **cash equity** and **options only** (NSE index options + MCX commodity options). The MCX near-month *futures* instrument key is used solely for price/data lookups — it is never opened as a position. Single-stock options/futures and index/commodity futures are out of scope; do not add openers for them.
- **Timezone / session closes:** all session/expiry math uses `ZoneInfo("Asia/Kolkata")` (IST). Two segment closes: **NSE = 15:30** (cash equity + index options), **MCX = 23:30** (commodity options' evening session). Segment is passed explicitly by the emitter — never inferred from a substring alone.
- **Never raise from broker/price fetch paths** — they return `None`/`[]` on failure; preserve that contract.

---

## Phase A — Remove Mutual Funds

Self-contained removal. `src/mf/` has no reverse dependencies into brain/agents/options; it only consumes shared infra. Blast radius is the scheduler entry, notifier/ledger/portfolio rendering, allocation guard, and DB columns (left nullable/dead to avoid a destructive migration on existing data).

### Task A1: Delete the `src/mf/` module and unregister its job

**Files:**
- Delete: `src/mf/__init__.py`, `src/mf/job.py`, `src/mf/scanner.py`, `src/mf/universe.py`, `src/mf/nav_fetcher.py`, `src/mf/universe_data/mf_universe.json`, `src/mf/universe_data/__init__.py`
- Delete tests: `tests/unit/test_mf_universe.py`, `test_mf_nav_fetcher.py`, `test_mf_scanner.py`, `tests/integration/test_phase4a_e2e.py`, `test_phase4a_close_at_expiry.py`
- Modify: `src/scheduler/scheduler.py:190-199` (remove `from src.mf.job import mf_scan_job` and the `mf_scan` `add_job`), docstring line 8-11
- Modify: `tests/unit/test_mf_scan_job.py` (currently in the git status as modified — delete it)

**Interfaces:**
- Produces: scheduler with 15 registered jobs (was 16 counting the duplicate `instant_emit`; `mf_scan` removed).

- [ ] **Step 1: Delete the mf source package and its unit tests**

```bash
git rm -r src/mf
git rm tests/unit/test_mf_universe.py tests/unit/test_mf_nav_fetcher.py tests/unit/test_mf_scanner.py tests/unit/test_mf_scan_job.py
git rm tests/integration/test_phase4a_e2e.py tests/integration/test_phase4a_close_at_expiry.py
```

- [ ] **Step 2: Remove the scheduler registration**

In `src/scheduler/scheduler.py`, delete the Phase 4a block:

```python
    # Phase 4a job
    from src.mf.job import mf_scan_job

    sched.add_job(
        mf_scan_job,
        CronTrigger(day_of_week="fri", hour=16, minute=0, timezone=IST),
        id="mf_scan",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
```

Update the module docstring (lines 8-11) to drop `mf_scan` from the job list and say "14 jobs" (15 `add_job` calls including the duplicate `instant_emit`).

- [ ] **Step 3: Run the scheduler lifecycle test to confirm it still starts**

Run: `python -m pytest tests/unit/test_scheduler_lifecycle.py -q`
Expected: PASS (this test is already in your working set as modified — adjust any hard-coded job count/`mf_scan` assertion to match the new set).

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "feat(mf): remove mutual-fund module and unregister mf_scan job"
```

### Task A2: Strip MF branches from the notifier (MTM, emails, ledger workbook)

**Files:**
- Modify: `src/notifier/jobs.py` — remove `from src.mf.nav_fetcher import get_nav` (line 29) and the `elif trade.asset_class == "mf": price = get_nav(...)` branch in `mark_to_market_job` (lines 269-270); `thesis_reeval_job` skip set (line 353) becomes `("option",)` only
- Modify: `src/notifier/email_templates.py` — remove the MF Picks digest section (lines 316-363) and the MF asset-label branch (lines 417-419)
- Modify: `src/notifier/ledger_writer.py` — remove `MF_HEADERS` (line 50), `_write_mf_sheet()` (line 297), and its call (line 89)
- Delete tests: `tests/unit/test_mtm_mf_dispatch.py`, `test_email_templates_mf.py`, `test_ledger_writer_mf.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `mark_to_market_job` dispatches only `option` vs default (equity/commodity); ledger workbook has no MF sheet.

- [ ] **Step 1: Delete the MF-specific notifier tests**

```bash
git rm tests/unit/test_mtm_mf_dispatch.py tests/unit/test_email_templates_mf.py tests/unit/test_ledger_writer_mf.py
```

- [ ] **Step 2: Remove the MF MTM branch in `jobs.py`**

Delete the import `from src.mf.nav_fetcher import get_nav` and change the price dispatch in `mark_to_market_job` from:

```python
                elif trade.asset_class == "mf":
                    price = get_nav(trade.mf_scheme_code)
                else:
                    price = get_close_price(trade.ticker)
```

to:

```python
                else:
                    price = get_close_price(trade.ticker)
```

- [ ] **Step 3: Remove MF sections from `email_templates.py` and `ledger_writer.py`**

Delete the MF Picks HTML block and the `mf`/asset-label branch in `email_templates.py`; delete `MF_HEADERS`, `_write_mf_sheet`, and its call in `ledger_writer.py`.

- [ ] **Step 4: Run the notifier tests**

Run: `python -m pytest tests/unit/test_mark_to_market*.py tests/unit/test_email_templates*.py tests/unit/test_ledger_writer*.py -q`
Expected: PASS (no MF references remain).

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "feat(mf): remove MF branches from MTM, emails, and ledger workbook"
```

### Task A3: Remove MF from allocation guard, portfolio, and API routes

**Files:**
- Modify: `src/ledger/allocation_guard.py` — drop `MF_PCT` (line 25), `CAPS["mf"]` (line 45), the `"mf"` key in `current_exposure` (line 61); redistribute the freed 20% into equity (0.60→0.70) and option (0.20→0.30), or set via existing `ALLOCATION_EQUITY_PCT`/`ALLOCATION_OPTION_PCT` env
- Modify: `src/portfolio/service.py` — remove `_asset_class_of` mf branch (138-139), `_holding_from_mf()` (233-253), MF sheet read (392-398), mf filter (389)
- Modify: `src/portfolio/schemas.py:16` — `AssetClass = Literal["equity","option","commodity"]`
- Modify: `src/api/portfolio_route.py` — remove `_render_open_mf()` (276-299) and the MF sub-tab HTML/CSS (610-687)
- Modify: `src/api/positions_routes.py` — remove MF-position handling (35-36, 133, 143-153)
- Delete test: `tests/unit/test_phase4a_tables.py` (asserts MF columns); adjust any allocation-guard test asserting `mf` cap

**Interfaces:**
- Produces: `can_open(db, asset_class, notional)` accepts only `equity`/`option`/`commodity`; `AssetClass` literal has no `mf`.

- [ ] **Step 1: Update allocation guard and its test**

In `src/ledger/allocation_guard.py` remove all `mf` references. Set defaults so caps sum to 1.0 without MF (e.g. equity 0.70, option 0.30, or keep commodity as a slice — match whatever the current `CAPS` structure expects). Update the guard's unit test accordingly.

- [ ] **Step 2: Remove MF from portfolio service, schemas, and routes**

Delete the MF helper functions and branches listed above. `AssetClass` literal loses `"mf"`.

- [ ] **Step 3: Delete the MF-columns table test**

```bash
git rm tests/unit/test_phase4a_tables.py
```

- [ ] **Step 4: Run portfolio + allocation tests**

Run: `python -m pytest tests/unit/test_allocation_guard.py tests/unit/test_portfolio*.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "feat(mf): remove MF from allocation guard, portfolio, and API routes"
```

> **DB columns note:** the nullable MF columns on `BrainCall`/`PaperTrade` (`mf_scheme_code`, `sharpe_at_pick`, etc.) are left in place — dropping columns in SQLite requires a table rebuild and they're harmless when unused. Do **not** write a destructive migration.

---

## Phase B — Honor stored exit price for options & commodities

Today `evaluate_exit_option` recomputes `target = entry*2.0` / `stop = entry*0.5` and ignores the Greek-aware `trade.target_price`/`trade.stop_loss` that `compute_option_levels` stored at open. This phase makes the option exit path read the stored levels (the equity path in `ledger.evaluate_exit` already does), falling back to the ratio band only when a stored level is missing.

### Task B1: `evaluate_exit_option` uses stored `target_price`/`stop_loss`

**Files:**
- Modify: `src/options/ledger_helpers.py:151-194` (`evaluate_exit_option`)
- Test: `tests/unit/test_options_ledger_helpers.py` (already in working set)

**Interfaces:**
- Consumes: `PaperTrade.target_price`, `PaperTrade.stop_loss` (already populated by all option openers).
- Produces: `evaluate_exit_option(db, trade, current_premium) -> bool` — unchanged signature; closes at the stored level when set.

- [ ] **Step 1: Write the failing test**

Add to `tests/unit/test_options_ledger_helpers.py`:

```python
def test_exit_uses_stored_target_not_ratio(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=80.0, target_price=130.0)  # entry set below
    trade = open_option_trade(db, call, premium=100.0, lot_size=50, lots=1)
    # Stored target 130 (< 2x=200). Ratio logic would NOT close at 135; stored must.
    closed = evaluate_exit_option(db, trade, current_premium=135.0)
    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 130.0


def test_exit_uses_stored_stop_not_ratio(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=90.0, target_price=140.0)
    trade = open_option_trade(db, call, premium=100.0, lot_size=50, lots=1)
    # Stored stop 90 (> 0.5x=50). Ratio logic would NOT close at 88; stored must.
    closed = evaluate_exit_option(db, trade, current_premium=88.0)
    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 90.0


def test_exit_falls_back_to_ratio_when_levels_missing(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, stop_loss=None, target_price=None)
    # open_option_trade rejects None levels via trade_guard, so construct a trade
    # with null levels directly to exercise the fallback branch.
    trade = _make_open_option_trade(db, entry=100.0, stop_loss=None, target_price=None)
    assert evaluate_exit_option(db, trade, current_premium=205.0) is True
    assert trade.exit_price == 200.0  # 2.0x fallback
```

(`_make_option_call` / `_make_open_option_trade` — reuse or add small builders following the existing helpers in this test file.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/unit/test_options_ledger_helpers.py -k "stored or fallback" -v`
Expected: FAIL (current code closes at 200/50 ratio, not stored 130/90).

- [ ] **Step 3: Implement the stored-level exit**

Replace the target/stop computation in `evaluate_exit_option`:

```python
    entry = trade.entry_price
    # Prefer the stored expected-exit levels (Greek-aware, set at open by
    # compute_option_levels). Fall back to the flat ratio band only when a
    # level is missing — mirrors the equity path in ledger.evaluate_exit.
    target_price = (trade.target_price
                    if trade.target_price is not None
                    else entry * OPTION_TARGET_RATIO)
    stop_price = (trade.stop_loss
                  if trade.stop_loss is not None
                  else entry * OPTION_STOP_RATIO)
```

The three trigger blocks below (target → stop → expiry) stay as-is; they now compare against the stored levels.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/unit/test_options_ledger_helpers.py -v`
Expected: PASS (including pre-existing tests — the ratio fallback keeps them green).

- [ ] **Step 5: Commit**

```bash
git add src/options/ledger_helpers.py tests/unit/test_options_ledger_helpers.py
git commit -m "fix(options): auto-exit at stored target/stop, ratio only as fallback"
```

---

## Phase C — Propose → Approve → Open flow

Signal emitters stop auto-opening. Instead they create a `TradeProposal` (thin decision-wrapper over the already-persisted `BrainCall`, which carries direction/levels/option-meta). Proposals surface in the React app; approving one enforces the global cap and runs the existing ledger opener at a **fresh** price; proposals expire at session close.

### Task C1: `TradeProposal` model + additive migration

**Files:**
- Modify: `src/data/database.py` (add model near `PaperTrade`, extend `_additive_sqlite_migration`)
- Test: `tests/unit/test_trade_proposal_model.py` (create)

**Interfaces:**
- Produces: `class TradeProposal(Base)` with fields:
  `id:int PK`, `proposal_id:str unique`, `call_id:str FK brain_calls unique`, `asset_class:str`, `ticker:str`, `direction:str`, `proposed_entry_price:float`, `proposed_stop:float|None`, `proposed_target:float|None`, `instrument_summary:str|None`, `status:str="pending"`, `created_at:datetime`, `expires_at:datetime`, `decided_at:datetime|None`, `resulting_trade_id:str|None`.
  Status values: `pending`, `approved`, `rejected`, `expired`.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_trade_proposal_model.py
from datetime import datetime
from src.data.database import TradeProposal

def test_trade_proposal_defaults(in_memory_db):
    db = in_memory_db
    p = TradeProposal(
        proposal_id="p1", call_id="c1", asset_class="option",
        ticker="NIFTY", direction="BUY", proposed_entry_price=100.0,
        proposed_stop=80.0, proposed_target=130.0,
        instrument_summary="NIFTY 24000 CE 25-Jul",
        created_at=datetime.utcnow(), expires_at=datetime.utcnow(),
    )
    db.add(p); db.commit()
    got = db.query(TradeProposal).filter_by(proposal_id="p1").one()
    assert got.status == "pending"
    assert got.resulting_trade_id is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/unit/test_trade_proposal_model.py -v`
Expected: FAIL `ImportError: cannot import name 'TradeProposal'`.

- [ ] **Step 3: Add the model + migration**

In `src/data/database.py`, define the model:

```python
class TradeProposal(Base):
    __tablename__ = "trade_proposals"
    id = Column(Integer, primary_key=True, autoincrement=True)
    proposal_id = Column(String, unique=True, nullable=False, index=True)
    call_id = Column(String, ForeignKey("brain_calls.call_id"), unique=True, nullable=False)
    asset_class = Column(String, nullable=False)
    ticker = Column(String, nullable=False)
    direction = Column(String, nullable=False)
    proposed_entry_price = Column(Float, nullable=False)
    proposed_stop = Column(Float, nullable=True)
    proposed_target = Column(Float, nullable=True)
    instrument_summary = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending", index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    decided_at = Column(DateTime, nullable=True)
    resulting_trade_id = Column(String, ForeignKey("paper_trades.trade_id"), nullable=True)
```

`create_all` handles fresh DBs; for existing SQLite files the table is new so `create_all` creates it (no ALTER needed). No change to `_additive_sqlite_migration` required unless the table pre-exists with fewer columns.

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/unit/test_trade_proposal_model.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/data/database.py tests/unit/test_trade_proposal_model.py
git commit -m "feat(proposals): add TradeProposal model"
```

### Task C2: Proposal service — create, list, expire, and session-close helper

**Files:**
- Create: `src/options/proposals.py` (proposal lifecycle, no HTTP/scheduler coupling)
- Test: `tests/unit/test_proposals_service.py`

**Interfaces:**
- Produces:
  - `session_close_expiry(segment:str, now:datetime|None=None) -> datetime` — `segment=="MCX"` → today's 23:30 IST close; anything else → 15:30 IST (NSE). Returned as a naive UTC datetime for storage.
  - `create_proposal(db, call, proposed_entry_price, instrument_summary=None, segment=None) -> TradeProposal|None` — idempotent on `call_id`; returns existing if present. Copies `call.stop_loss`/`call.target_price` into `proposed_stop`/`proposed_target`. `segment` is passed explicitly by the emitter (`"NSE"` or `"MCX"`); when `None` it defaults to `"MCX"` only if the underlying/ticker matches a known MCX marker, else `"NSE"`.
  - `list_pending(db) -> list[TradeProposal]` — lazily marks any past-`expires_at` pending rows as `expired`, commits, then returns the still-pending rows newest-first.
  - `expire_stale(db, now:datetime|None=None) -> int` — bulk-marks pending rows with `expires_at <= now` as `expired`; returns count.

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_proposals_service.py
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from src.data.database import TradeProposal, BrainCall
from src.options.proposals import (
    session_close_expiry, create_proposal, list_pending, expire_stale,
)
IST = ZoneInfo("Asia/Kolkata")

def test_session_close_nse_vs_mcx():
    noon = datetime(2026, 7, 17, 12, 0, tzinfo=IST)
    nse = session_close_expiry("NSE", now=noon)
    mcx = session_close_expiry("MCX", now=noon)
    # Stored as naive UTC; NSE close 15:30 IST == 10:00 UTC, MCX 23:30 IST == 18:00 UTC
    assert nse.hour == 10 and nse.minute == 0
    assert mcx.hour == 18 and mcx.minute == 0

def test_commodity_option_expires_at_mcx_close(in_memory_db):
    # Regression guard: a GOLDM option (underlying does NOT start with "MCX")
    # must still get the 23:30 MCX evening-session close, not 15:30 NSE.
    db = in_memory_db
    call = _make_option_call(db, call_id="cg", option_underlying="GOLDM")
    p = create_proposal(db, call, proposed_entry_price=100.0, segment="MCX")
    assert p.expires_at.hour == 18 and p.expires_at.minute == 0  # 23:30 IST == 18:00 UTC

def test_create_proposal_idempotent(in_memory_db):
    db = in_memory_db
    call = _make_call(db, call_id="c1", stop_loss=80.0, target_price=130.0)
    p1 = create_proposal(db, call, proposed_entry_price=100.0, segment="NSE")
    p2 = create_proposal(db, call, proposed_entry_price=101.0, segment="NSE")
    assert p1.proposal_id == p2.proposal_id
    assert p1.proposed_target == 130.0

def test_list_pending_expires_stale(in_memory_db):
    db = in_memory_db
    call = _make_call(db, call_id="c1")
    p = create_proposal(db, call, proposed_entry_price=100.0, segment="NSE")
    p.expires_at = datetime.utcnow() - timedelta(hours=1)
    db.commit()
    assert list_pending(db) == []
    assert db.query(TradeProposal).filter_by(proposal_id=p.proposal_id).one().status == "expired"
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/unit/test_proposals_service.py -v`
Expected: FAIL `ModuleNotFoundError: src.options.proposals`.

- [ ] **Step 3: Implement `src/options/proposals.py`**

```python
"""TradeProposal lifecycle: create (idempotent), list-with-lazy-expire, bulk expire."""
import logging
from datetime import datetime, time
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from src.data.database import BrainCall, TradeProposal

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
_NSE_CLOSE = time(15, 30)
_MCX_CLOSE = time(23, 30)
# Commodity-option underlyings that trade the MCX evening session but whose
# symbol does NOT start with "MCX". Used only as a fallback when the emitter
# doesn't pass an explicit segment.
_MCX_MARKERS = ("MCX", "GOLD", "CRUDE", "SILVER", "COPPER", "NATGAS", "NATURALGAS")


def _infer_segment(symbol: str) -> str:
    s = (symbol or "").upper()
    return "MCX" if any(m in s for m in _MCX_MARKERS) else "NSE"


def session_close_expiry(segment: str, now: datetime | None = None) -> datetime:
    """segment == "MCX" -> 23:30 IST close; anything else -> 15:30 IST (NSE)."""
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    close_t = _MCX_CLOSE if segment.upper() == "MCX" else _NSE_CLOSE
    close_ist = now.replace(hour=close_t.hour, minute=close_t.minute,
                            second=0, microsecond=0)
    # Store as naive UTC (matches the rest of the schema's utcnow() usage).
    return close_ist.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def create_proposal(db: Session, call: BrainCall, proposed_entry_price: float,
                    instrument_summary: str | None = None,
                    segment: str | None = None) -> TradeProposal | None:
    existing = db.query(TradeProposal).filter_by(call_id=call.call_id).first()
    if existing is not None:
        return existing
    if segment is None:
        segment = _infer_segment(call.option_underlying or call.ticker)
    p = TradeProposal(
        proposal_id=uuid4().hex,
        call_id=call.call_id,
        asset_class=call.asset_class or "equity",
        ticker=call.ticker,
        direction=call.direction,
        proposed_entry_price=proposed_entry_price,
        proposed_stop=call.stop_loss,
        proposed_target=call.target_price,
        instrument_summary=instrument_summary,
        status="pending",
        created_at=datetime.utcnow(),
        expires_at=session_close_expiry(segment),
    )
    db.add(p); db.commit()
    return p


def expire_stale(db: Session, now: datetime | None = None) -> int:
    now = now or datetime.utcnow()
    stale = (db.query(TradeProposal)
               .filter(TradeProposal.status == "pending",
                       TradeProposal.expires_at <= now).all())
    for p in stale:
        p.status = "expired"
        p.decided_at = now
    if stale:
        db.commit()
    return len(stale)


def list_pending(db: Session) -> list[TradeProposal]:
    expire_stale(db)
    return (db.query(TradeProposal)
              .filter_by(status="pending")
              .order_by(TradeProposal.created_at.desc()).all())
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/unit/test_proposals_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/options/proposals.py tests/unit/test_proposals_service.py
git commit -m "feat(proposals): proposal create/list/expire service + session-close helper"
```

### Task C3: Approval service — cap check + dispatch to existing openers

**Files:**
- Create: `src/options/approval.py`
- Test: `tests/unit/test_approval_service.py`

**Interfaces:**
- Consumes: `PaperTradeLedger.open_trade` (equity/commodity), `open_option_trade` + `get_option_snapshot` + `compute_option_levels` (option), `get_close_price` (equity), `list_pending`/`TradeProposal`.
- Produces:
  - `MAX_OPEN_TRADES:int` (env, default 10).
  - `open_slots_available(db) -> int` — `MAX_OPEN_TRADES − count(PaperTrade.status=="open")`.
  - `approve_proposal(db, proposal_id:str) -> ApprovalResult` — dataclass `{ok:bool, reason:str, trade_id:str|None}`. Rejects (`ok=False`) when proposal missing/not-pending or no slot; on success opens at a fresh price, sets proposal `approved` + `resulting_trade_id`.
  - `reject_proposal(db, proposal_id:str) -> bool` — marks `rejected`; returns success.

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_approval_service.py
import src.options.approval as approval
from src.data.database import PaperTrade

def test_approve_equity_opens_at_fresh_price(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    call = _make_equity_call(db, call_id="c1", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok and res.trade_id
    t = db.query(PaperTrade).filter_by(trade_id=res.trade_id).one()
    assert t.status == "open" and t.entry_price == 250.0
    assert prop.status == "approved" and prop.resulting_trade_id == res.trade_id

def test_approve_blocked_when_no_slots(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 0)
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is False and "cap" in res.reason.lower()
    assert prop.status == "pending"  # not consumed

def test_reject_marks_rejected(in_memory_db):
    db = in_memory_db
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    assert approval.reject_proposal(db, prop.proposal_id) is True
    assert prop.status == "rejected"
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/unit/test_approval_service.py -v`
Expected: FAIL `ModuleNotFoundError: src.options.approval`.

- [ ] **Step 3: Implement `src/options/approval.py`**

```python
"""Approve/reject a TradeProposal: enforce the global cap, open at a fresh price."""
import logging
import os
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.notifier.ledger import PaperTradeLedger
from src.notifier.price_fetcher import get_close_price  # equity/commodity spot
from src.options.chain_fetcher import get_option_snapshot
from src.options.ledger_helpers import open_option_trade
from src.options.levels import compute_option_levels, default_atr_pct_for_underlying

logger = logging.getLogger(__name__)
MAX_OPEN_TRADES = int(os.getenv("MAX_OPEN_TRADES", "10"))


@dataclass
class ApprovalResult:
    ok: bool
    reason: str
    trade_id: str | None = None


def open_slots_available(db: Session) -> int:
    n_open = db.query(PaperTrade).filter_by(status="open").count()
    return MAX_OPEN_TRADES - n_open


def _open_equity(db: Session, call: BrainCall) -> PaperTrade | None:
    price = get_close_price(call.ticker)
    if price is None or price <= 0:
        return None
    return PaperTradeLedger(db).open_trade(call, current_price=price)


def _open_option(db: Session, call: BrainCall) -> PaperTrade | None:
    snap = get_option_snapshot(call.option_underlying, call.option_strike,
                               call.option_expiry, call.option_type)
    if snap is None or snap.premium is None or snap.premium <= 0:
        return None
    # Recompute Greek-aware levels off the FRESH premium so the stored
    # expected-exit price matches the actual fill.
    atr_pct = default_atr_pct_for_underlying(call.option_underlying)
    stop, target = compute_option_levels(snap.premium, snap.delta, atr_pct)
    call.stop_loss, call.target_price = stop, target
    db.commit()
    return open_option_trade(
        db, call, premium=snap.premium,
        lot_size=call.option_lot_size or 1, lots=call.option_lots or 1,
        straddle_id=call.straddle_id, snapshot=snap,
    )


def approve_proposal(db: Session, proposal_id: str) -> ApprovalResult:
    p = db.query(TradeProposal).filter_by(proposal_id=proposal_id).first()
    if p is None:
        return ApprovalResult(False, "proposal not found")
    if p.status != "pending":
        return ApprovalResult(False, f"proposal is {p.status}")
    if open_slots_available(db) <= 0:
        return ApprovalResult(False, f"open-trade cap reached ({MAX_OPEN_TRADES})")

    call = db.query(BrainCall).filter_by(call_id=p.call_id).first()
    if call is None:
        return ApprovalResult(False, "originating call missing")

    trade = _open_option(db, call) if p.asset_class == "option" else _open_equity(db, call)
    if trade is None:
        return ApprovalResult(False, "could not price/open instrument")

    p.status = "approved"
    p.decided_at = datetime.utcnow()
    p.resulting_trade_id = trade.trade_id
    db.commit()
    return ApprovalResult(True, "opened", trade.trade_id)


def reject_proposal(db: Session, proposal_id: str) -> bool:
    p = db.query(TradeProposal).filter_by(proposal_id=proposal_id, status="pending").first()
    if p is None:
        return False
    p.status = "rejected"
    p.decided_at = datetime.utcnow()
    db.commit()
    return True
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/unit/test_approval_service.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/options/approval.py tests/unit/test_approval_service.py
git commit -m "feat(proposals): approval service with global open-trade cap"
```

### Task C4: Emitters create proposals instead of opening trades

**Files:**
- Modify: `src/notifier/jobs.py` — in `instant_emit_job`, replace `ledger.open_trade(...)` with `create_proposal(...)`; the "already handled" guard changes from `PaperTrade.trade_id.is_(None)` to "no proposal AND no trade for this call"
- Modify: `src/options/translation_job.py:~194`, `src/options/proactive_job.py:~116`, `src/options/commodity_job.py:~194,~248` — replace the `open_option_trade(...)` call with `create_proposal(db, call, proposed_entry_price=premium, instrument_summary=...)` (the synthetic option `BrainCall` is still persisted first so levels/meta live on it)
- Test: `tests/unit/test_instant_emit_proposes.py` (create), and update `test_proactive_job.py`, `test_commodity_job.py`, `test_open_option_trade_snapshot.py` expectations (already in working set) to assert a proposal is created, not a trade

**Interfaces:**
- Consumes: `create_proposal` (Task C2).
- Produces: emitters leave a `pending` `TradeProposal` per new signal; no `PaperTrade` until approval.

- [ ] **Step 1: Write the failing test for equity**

```python
# tests/unit/test_instant_emit_proposes.py
from src.data.database import TradeProposal, PaperTrade

def test_instant_emit_creates_proposal_not_trade(in_memory_db, monkeypatch, patched_llm):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 250.0)
    _seed_brain_call(db, call_id="c1", ticker="RELIANCE.NS",
                     stop_loss=240.0, target_price=270.0, asset_class="equity")
    from src.notifier.jobs import instant_emit_job
    instant_emit_job()
    assert db.query(TradeProposal).filter_by(call_id="c1", status="pending").count() == 1
    assert db.query(PaperTrade).filter_by(call_id="c1").count() == 0
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/unit/test_instant_emit_proposes.py -v`
Expected: FAIL (current code opens a `PaperTrade`).

- [ ] **Step 3: Refactor `instant_emit_job`**

Replace the eligibility query and the open call. Eligibility now excludes calls that already have a proposal *or* a trade:

```python
        from src.options.proposals import create_proposal
        from src.data.database import TradeProposal

        handled_call_ids = {
            r[0] for r in db.query(TradeProposal.call_id).all()
        } | {
            r[0] for r in db.query(PaperTrade.call_id).all()
        }
        q = db.query(BrainCall).filter(~BrainCall.call_id.in_(handled_call_ids or [""]))
        if mcx_only:
            q = q.filter(BrainCall.ticker.like("MCX\\_%", escape="\\"))
        new_calls = q.all()
```

Replace the open block (the `ledger.open_trade` path and `can_open` gate) with proposal creation. Keep the REVERSE-close behavior and the soft-notify email. The `can_open` allocation gate moves to approval-time (the cap is now the primary gate), so drop it here:

```python
                proposed = create_proposal(db, call, proposed_entry_price=price)
                if proposed is not None:
                    proposed_count += 1
```

Rename the summary counters accordingly (`opened` → `proposed_count`).

- [ ] **Step 4: Refactor the three option emitters**

In each option emitter, after the synthetic option `BrainCall` is persisted and levels are set, replace:

```python
        open_option_trade(db, call, premium=premium, lot_size=lot_size, lots=lots,
                          straddle_id=straddle_id, snapshot=snap)
```

with a `create_proposal` call that passes the **explicit segment** so the
proposal expires at the right session close (see the "No futures / session
closes" global constraints):

- `src/options/translation_job.py` and `src/options/proactive_job.py` (NIFTY/BankNIFTY index options) → `segment="NSE"`.
- `src/options/commodity_job.py` (GOLDM/CRUDEOILM — MCX evening session to 23:30) → `segment="MCX"`.

```python
        from src.options.proposals import create_proposal
        summary = f"{call.option_underlying} {call.option_strike} {call.option_type} {call.option_expiry:%d-%b}"
        create_proposal(db, call, proposed_entry_price=premium,
                        instrument_summary=summary, segment="NSE")   # commodity_job: segment="MCX"
```

- [ ] **Step 5: Update the affected emitter tests**

`test_proactive_job.py`, `test_commodity_job.py`, `test_open_option_trade_snapshot.py` should assert a `pending` `TradeProposal` (with the entry Greeks still captured on approval, not at proposal time) rather than an open `PaperTrade`. Move any snapshot-capture assertions into an approval-path test.

- [ ] **Step 6: Run the emitter tests**

Run: `python -m pytest tests/unit/test_instant_emit_proposes.py tests/unit/test_proactive_job.py tests/unit/test_commodity_job.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "feat(proposals): emitters create proposals instead of auto-opening trades"
```

### Task C5: FastAPI proposal endpoints

**Files:**
- Create: `src/api/proposals_routes.py`
- Modify: `src/main.py` (register the router)
- Test: `tests/integration/test_proposals_api.py`

**Interfaces:**
- Produces:
  - `GET /proposals` → `[{proposal_id, ticker, direction, asset_class, proposed_entry_price, proposed_stop, proposed_target, instrument_summary, created_at, expires_at}]` (pending only).
  - `POST /proposals/{proposal_id}/approve` → `200 {ok, trade_id}` or `409 {detail}` when capped/unpriceable.
  - `POST /proposals/{proposal_id}/reject` → `200 {ok:true}` or `404`.
  - `GET /proposals/slots` → `{max, open, available}`.

- [ ] **Step 1: Write the failing API test**

```python
# tests/integration/test_proposals_api.py
def test_list_and_approve_flow(client, in_memory_db, monkeypatch):
    db = in_memory_db
    import src.options.approval as approval
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    call = _seed_equity_call(db, "c1", stop_loss=240.0, target_price=270.0)
    _seed_pending_proposal(db, call, "p1", asset_class="equity", entry=248.0)

    r = client.get("/proposals")
    assert r.status_code == 200 and r.json()[0]["proposal_id"] == "p1"

    r = client.post("/proposals/p1/approve")
    assert r.status_code == 200 and r.json()["ok"] is True

    assert client.get("/proposals").json() == []  # no longer pending
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/integration/test_proposals_api.py -v`
Expected: FAIL `404` (route not registered).

- [ ] **Step 3: Implement the router**

```python
# src/api/proposals_routes.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.data.database import get_db
from src.options.approval import approve_proposal, reject_proposal, open_slots_available, MAX_OPEN_TRADES
from src.options.proposals import list_pending

router = APIRouter(prefix="/proposals", tags=["proposals"])


@router.get("")
def get_proposals(db: Session = Depends(get_db)):
    return [
        {
            "proposal_id": p.proposal_id, "ticker": p.ticker,
            "direction": p.direction, "asset_class": p.asset_class,
            "proposed_entry_price": p.proposed_entry_price,
            "proposed_stop": p.proposed_stop, "proposed_target": p.proposed_target,
            "instrument_summary": p.instrument_summary,
            "created_at": p.created_at.isoformat(),
            "expires_at": p.expires_at.isoformat(),
        }
        for p in list_pending(db)
    ]


@router.get("/slots")
def get_slots(db: Session = Depends(get_db)):
    avail = open_slots_available(db)
    return {"max": MAX_OPEN_TRADES, "open": MAX_OPEN_TRADES - avail, "available": avail}


@router.post("/{proposal_id}/approve")
def post_approve(proposal_id: str, db: Session = Depends(get_db)):
    res = approve_proposal(db, proposal_id)
    if not res.ok:
        raise HTTPException(status_code=409, detail=res.reason)
    return {"ok": True, "trade_id": res.trade_id}


@router.post("/{proposal_id}/reject")
def post_reject(proposal_id: str, db: Session = Depends(get_db)):
    if not reject_proposal(db, proposal_id):
        raise HTTPException(status_code=404, detail="proposal not found or not pending")
    return {"ok": True}
```

Register in `src/main.py`:

```python
from src.api.proposals_routes import router as proposals_router
app.include_router(proposals_router)
```

> If `get_db` doesn't exist in `src/data/database.py`, add the standard FastAPI session dependency:
> ```python
> def get_db():
>     db = SessionLocal()
>     try:
>         yield db
>     finally:
>         db.close()
> ```
> and confirm the test's `client` fixture overrides it to the in-memory session (follow the existing pattern in `tests/integration/` for other routers).

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/integration/test_proposals_api.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/proposals_routes.py src/main.py tests/integration/test_proposals_api.py
git commit -m "feat(proposals): FastAPI list/approve/reject/slots endpoints"
```

### Task C6: Scheduler — session-close expiry job

**Files:**
- Modify: `src/scheduler/scheduler.py` (register `proposal_expiry`), `src/scheduler/jobs.py` (job body)
- Test: `tests/unit/test_proposal_expiry_job.py`

**Interfaces:**
- Produces: `proposal_expiry_job()` — calls `expire_stale(db)` and records a `SchedulerJobRun`. Registered at 15:35 and 23:35 IST Mon-Fri.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_proposal_expiry_job.py
from datetime import datetime, timedelta
from src.data.database import TradeProposal

def test_expiry_job_marks_stale(in_memory_db, monkeypatch):
    db = in_memory_db
    _patch_session_local(monkeypatch, db)
    call = _seed_call(db, "c1")
    p = _seed_pending_proposal(db, call, "p1", entry=100.0)
    p.expires_at = datetime.utcnow() - timedelta(minutes=1); db.commit()
    from src.scheduler.jobs import proposal_expiry_job
    proposal_expiry_job()
    assert db.query(TradeProposal).filter_by(proposal_id="p1").one().status == "expired"
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/unit/test_proposal_expiry_job.py -v`
Expected: FAIL (`proposal_expiry_job` not defined).

- [ ] **Step 3: Implement the job + registration**

In `src/scheduler/jobs.py`:

```python
def proposal_expiry_job():
    from src.data.database import SessionLocal, SchedulerJobRun
    from src.options.proposals import expire_stale
    db = SessionLocal()
    run = SchedulerJobRun(job_name="proposal_expiry"); db.add(run); db.commit()
    try:
        n = expire_stale(db)
        run.status = "success"; run.summary = f"{n} proposals expired"
    except Exception as e:
        run.status = "error"; run.error = str(e)
    finally:
        run.finished_at = datetime.utcnow(); db.commit(); db.close()
```

In `src/scheduler/scheduler.py`, register it (two fixed times cover both session closes):

```python
    from src.scheduler.jobs import proposal_expiry_job
    sched.add_job(
        proposal_expiry_job,
        CronTrigger(day_of_week="mon-fri", hour="15,23", minute=35, timezone=IST),
        id="proposal_expiry", coalesce=True, max_instances=1, replace_existing=True,
    )
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest tests/unit/test_proposal_expiry_job.py tests/unit/test_scheduler_lifecycle.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "feat(proposals): session-close expiry job"
```

### Task C7: React approval panel

**Files:**
- Modify: `frontend/src/apiClient.js` (add proposal methods)
- Create: `frontend/src/components/ProposalsPanel.jsx`
- Modify: `frontend/src/App.jsx` (mount the panel / add a tab following the existing pattern)

**Interfaces:**
- Consumes: `GET /proposals`, `GET /proposals/slots`, `POST /proposals/{id}/approve`, `POST /proposals/{id}/reject`.

- [ ] **Step 1: Add apiClient methods**

In `frontend/src/apiClient.js`, extend the `api` object:

```javascript
  proposals: () => apiClient.get('/proposals').then((r) => r.data),
  proposalSlots: () => apiClient.get('/proposals/slots').then((r) => r.data),
  approveProposal: (id) => apiClient.post(`/proposals/${encodeURIComponent(id)}/approve`).then((r) => r.data),
  rejectProposal: (id) => apiClient.post(`/proposals/${encodeURIComponent(id)}/reject`).then((r) => r.data),
```

- [ ] **Step 2: Create `ProposalsPanel.jsx`**

```jsx
import { useEffect, useState } from 'react';
import { api, apiErrorMessage } from '../apiClient';

export default function ProposalsPanel() {
  const [rows, setRows] = useState([]);
  const [slots, setSlots] = useState(null);
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState('');

  const load = async () => {
    try {
      const [p, s] = await Promise.all([api.proposals(), api.proposalSlots()]);
      setRows(p); setSlots(s); setErr('');
    } catch (e) { setErr(apiErrorMessage(e)); }
  };
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, []);

  const act = async (id, kind) => {
    setBusy(id);
    try {
      if (kind === 'approve') await api.approveProposal(id);
      else await api.rejectProposal(id);
      await load();
    } catch (e) { setErr(apiErrorMessage(e)); }
    finally { setBusy(null); }
  };

  return (
    <div className="proposals-panel">
      <h2>Pending Trade Proposals {slots && `— ${slots.open}/${slots.max} open (${slots.available} free)`}</h2>
      {err && <p className="error">{err}</p>}
      {rows.length === 0 && <p>No pending proposals.</p>}
      {rows.map((p) => (
        <div key={p.proposal_id} className="proposal-row">
          <span>{p.instrument_summary || p.ticker} · {p.direction} · entry {p.proposed_entry_price} · SL {p.proposed_stop} · TGT {p.proposed_target}</span>
          <button disabled={busy === p.proposal_id || (slots && slots.available <= 0)}
                  onClick={() => act(p.proposal_id, 'approve')}>Approve</button>
          <button disabled={busy === p.proposal_id}
                  onClick={() => act(p.proposal_id, 'reject')}>Reject</button>
        </div>
      ))}
    </div>
  );
}
```

- [ ] **Step 3: Mount it in `App.jsx`**

Add `<ProposalsPanel />` to the portfolio view / add a "Proposals" tab following the existing tab pattern in `App.jsx`.

- [ ] **Step 4: Manual verification (see Verification section)**

- [ ] **Step 5: Commit**

```bash
git add frontend/src/apiClient.js frontend/src/components/ProposalsPanel.jsx frontend/src/App.jsx
git commit -m "feat(proposals): React approval panel with approve/reject + slot counter"
```

---

## Verification (end-to-end)

1. **Full unit + integration suite:**
   `python -m pytest -q` — expect green (MF tests removed, new proposal/approval tests passing).

2. **Backend live smoke (paper, no real orders):**
   - Ensure `.env` has today's `UPSTOX_ACCESS_TOKEN` (`python -m src.broker.upstox_login`) and `GEMINI_API_KEY`.
   - Start the API: `uvicorn src.main:app --reload`.
   - Trigger an emitter (e.g. hit the debug `/brain/run-article` with a bullish article, or wait for `instant_emit`), then:
     - `curl localhost:8000/proposals` → shows the pending proposal with entry/stop/target.
     - `curl localhost:8000/proposals/slots` → `{"max":10,"open":0,"available":10}`.
     - `curl -X POST localhost:8000/proposals/<id>/approve` → `{"ok":true,"trade_id":"..."}`; a `PaperTrade` now exists (`status="open"`), and — if `BROKER_MIRROR_ENABLED=1` — a `sandbox_orders` row appears.
   - Approve until 10 open trades, then approve an 11th → `409 open-trade cap reached (10)`.

3. **Exit-at-stored-price check (Phase B):**
   Open an option trade with a stored target below 2×entry (e.g. entry 100, target 130). Run `mark_to_market_job()` with a mocked premium of 135 → trade closes `closed_target` at 130, not held to 200.

4. **Expiry / session-hours check (Phase C):**
   - Create a proposal, set its `expires_at` to the past, run `proposal_expiry_job()` → status becomes `expired` and it drops off `GET /proposals`.
   - Confirm segment handling: an NSE index-option proposal expires at 15:30 IST; a GOLDM/CRUDEOILM commodity-option proposal expires at **23:30 IST** (so it stays approvable through the MCX evening session, not cut off at 15:30). Covered by `test_commodity_option_expires_at_mcx_close`.

5. **No-futures guard:** grep the tree for any position opener that isn't cash-equity or option — there should be none. `git grep -nE "futures|FUT" src/options src/notifier` should surface only MCX *price/data* lookups, never a `PaperTrade` opener.

6. **Frontend:** `cd frontend && npm run dev`, open the app, confirm the Proposals panel lists the pending proposal, the slot counter reads `0/10`, Approve opens the trade (row disappears, counter increments), Reject removes it.

## Rollout notes / open tradeoffs

- **Open price on approval:** approval opens at the **fresh** price at click time (equity via `get_close_price`, option via a fresh `get_option_snapshot`), and option levels are **recomputed** off that fresh premium so the stored expected-exit matches the fill. The `proposed_entry_price` shown in the queue is an estimate from proposal time.
- **Allocation guard vs cap:** the global `MAX_OPEN_TRADES` cap is now the primary gate. The per-asset-class notional `allocation_guard` still exists; decide during Task A3 whether to keep it as a secondary check inside the openers or retire it. Default: keep it (belt-and-suspenders).
- **Emails:** instant/soft notification emails still fire on signal; consider retitling them "proposal awaiting approval" in a follow-up (not in this plan's scope).
