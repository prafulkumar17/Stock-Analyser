# Upstox Sandbox Mirror — Design

**Date:** 2026-05-08
**Status:** Pending user review
**Phase:** Post-4b-iii enhancement; depends on the existing Upstox broker integration (2026-04-27).

## Background

Today the brain emits `BrainCall` rows that downstream jobs translate into local `paper_trades` rows and an Excel mirror at `ledger.xlsx`. The user only sees this through email digests and the spreadsheet. There is no visual portfolio they can open in a familiar broker UI.

The existing Upstox integration (`src/broker/upstox_client.py`) is **read-only** today — option chains, historical prices, spot quotes. It has no order-placement code path.

The user's goal: *"see the profit and loss happening like a normal human being would buy or sell stock/commodity, just maintain a portfolio like it."* Concretely — when the brain opens or closes a paper trade, the same trade should also appear in the user's Upstox app via Upstox's sandbox/paper-trading environment, so they can browse positions, watch P&L, and develop intuition about the brain's behavior.

A separate, parked spec (Spec 2 — single-stock option translation) will later make the brain emit single-stock option trades like `ASIANPAINT 3000 CE` instead of always proxying to NIFTY/BankNIFTY. That work is independent of this mirror and ships afterwards.

## Scope

**In scope:**

- Mirror **opens** and **closes** of local paper trades to Upstox sandbox via market orders.
- Two asset classes: NSE/BSE **equity** and NSE F&O **index options**.
- Best-effort delivery: failures are logged and quarantined in a new `sandbox_orders` event-log table; the local trade is **never** rolled back due to a mirror failure.
- New `place_order` function on `upstox_client`.
- Env-var-gated activation (`BROKER_MIRROR_ENABLED=1`) so the existing live-money client stays untouched until the user explicitly opts in.
- Daily digest gains one summary line: `"Sandbox mirror: X sent, Y errors today."`

**Out of scope (deferred or won't-do):**

- **Backfill**: existing open paper trades are not pushed to sandbox retroactively. Only new trades from go-live.
- **Retry queue**: failed mirrors are recorded but not automatically retried. Best-effort = single attempt. Adding a retry job later is a clean follow-up if needed.
- **Cash / position reconciliation**: we never read positions or cash balance back from sandbox. The local DB stays the single source of truth.
- **Limit / hybrid order types**: market orders only — matches the user's "keep it simple" constraint.
- **MF mirror**: Upstox sandbox doesn't support MF orders via API; MF trades stay local-only.
- **Bare MCX commodity signals (`MCX_GOLD`, `MCX_CRUDE` etc.)**: these BrainCalls are *spot signals*, not orderable contracts. They will not be mirrored. Only commodity *options* flow through.
- **MCX commodity options**: best-effort. If Upstox sandbox refuses the order (segment unsupported in sandbox, instrument key missing), the failure is logged in `sandbox_orders` and the local trade lives on. We do not pre-flight-check sandbox MCX support — let the failure speak for itself.
- **Single-stock option translation**: that's Spec 2.
- **Pre-deployment Upstox sandbox app provisioning**: the user creates the sandbox developer app, generates the access token, and populates `.env`. The code can ship with empty env vars; it'll just no-op until populated.

## Non-Goals

- Order-fill realism. We deliberately use market orders and accept that sandbox slippage may differ from local recorded entry prices. Visualization > simulation accuracy.
- A pluggable multi-broker abstraction. Single broker (Upstox) is hard-coded, consistent with the existing `broker_integration` spec.
- Replacing the local DB / Excel ledger. Both stay; they remain authoritative.
- Surfacing per-mirror failure to the user via email. Failures are logged; only the daily digest mentions counts.

## Architecture

```
brain emits BrainCall (or proactive_scan_job emits one directly)
  → instant_emit_job / option_translation_job / commodity_option_emit_job /
    option_proactive_job / commodity_proactive_job
       │
       └─ ledger.open_trade(...)  /  db.add(PaperTrade(...))
          db.commit()                                          [LOCAL — source of truth]
          ↓
          paper_broker.mirror_open(trade)                      [NEW — best-effort]
            ├─ if not BROKER_MIRROR_ENABLED → return
            ├─ params = _build_open_params(trade)
            │    ├─ asset_class='equity'  → instrument_key from ticker, qty from trade.quantity
            │    ├─ asset_class='option'  → instrument_key from underlying+strike+expiry+CE/PE,
            │    │                          qty = trade.option_lots × trade.option_lot_size
            │    └─ otherwise (mf, bare commodity) → return None (silent skip)
            ├─ try:
            │    resp = upstox_client.place_order(params, transaction_type=BUY/SELL)
            │    db.add(SandboxOrder(status='sent', upstox_order_id=resp.order_id, ...))
            ├─ except Exception as e:
            │    log + db.add(SandboxOrder(status='error', error_msg=str(e), ...))
            └─ db.commit()

mark_to_market_job / evaluate_exit_option / close_for_reverse triggers exit
  → ledger.evaluate_exit / evaluate_exit_option closes local trade
     db.commit()                                               [LOCAL — closed]
     ↓
     paper_broker.mirror_close(trade, exit_reason)             [NEW]
       └─ same shape; opposite transaction_type
```

The sandbox URL is controlled by the existing `UPSTOX_BASE_URL` env var. `BROKER_MIRROR_ENABLED` is a separate hard-off switch so a misconfigured base URL can't accidentally fire orders on the live-money endpoint.

## Components

### New files

#### `src/broker/paper_broker.py`

Two public functions:

```python
def mirror_open(trade: PaperTrade) -> None:
    """Best-effort: record an open in Upstox sandbox. Never raises."""

def mirror_close(trade: PaperTrade, exit_reason: str) -> None:
    """Best-effort: record a close in Upstox sandbox. Never raises."""
```

Internal helpers:

- `_should_mirror() -> bool` — reads `BROKER_MIRROR_ENABLED` env var
- `_build_open_params(trade) -> Optional[OrderParams]` — equity vs option resolution; returns `None` for unmirrorable asset classes
- `_build_close_params(trade) -> Optional[OrderParams]` — same instrument as open, opposite direction
- `_record(db, trade, action, params, status, upstox_order_id, error_msg)` — single helper that writes a `SandboxOrder` row and commits

Both public functions follow the same shape:
1. `_should_mirror()` check — return early if disabled.
2. Build params — if `None`, return without writing a row.
3. Try-except around the Upstox call.
4. Always commit the `SandboxOrder` record (even on error), then return.
5. Outermost `try/except Exception` so a payload-builder bug never propagates.

#### `src/data/database.py:SandboxOrder`

New SQLAlchemy model + table:

```python
class SandboxOrder(Base):
    __tablename__ = "sandbox_orders"

    id = Column(Integer, primary_key=True)
    trade_id = Column(Integer, ForeignKey("paper_trades.trade_id"), index=True)
    action = Column(String, nullable=False)            # 'open' | 'close'
    instrument_key = Column(String, nullable=False)
    quantity = Column(Integer, nullable=False)
    transaction_type = Column(String, nullable=False)  # 'BUY' | 'SELL'
    status = Column(String, nullable=False)            # 'sent' | 'error'
    upstox_order_id = Column(String, nullable=True)
    error_msg = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
```

Append-only. One row per mirror attempt. Lets you trivially `SELECT * FROM sandbox_orders WHERE status='error' ORDER BY created_at DESC` to see what failed.

### Modified files

Each adds **one line** after an existing `db.commit()` in trade-lifecycle paths:

- `src/notifier/ledger.py` — `open_trade`, `evaluate_exit` (close path), `close_for_reverse`
- `src/options/translation_job.py` — after `db.add(PaperTrade(...))` + `db.commit()`
- `src/options/proactive_job.py` — `_emit_leg` (called twice per straddle)
- `src/options/commodity_job.py` — `commodity_option_emit_job` open path (close path lives in `evaluate_exit_option` below)
- `src/options/ledger_helpers.py` — `evaluate_exit_option` close path (covers all option closes — index and commodity)

#### `src/broker/upstox_client.py:place_order(...)`

```python
def place_order(
    instrument_key: str,
    quantity: int,
    transaction_type: str,    # 'BUY' or 'SELL'
    *,
    product: str = "I",       # Intraday by default (sandbox-friendly)
    order_type: str = "MARKET",
    validity: str = "DAY",
) -> Optional[dict]:
    """
    POST /v2/order/place. Returns parsed JSON dict on 2xx, None on any failure.
    Mirrors the existing client style (never raises, returns None on auth/non-2xx).
    """
```

Same auth / header / error pattern as the existing read-only methods.

### Env vars

- `BROKER_MIRROR_ENABLED` (new) — `"1"` to enable, default off
- `UPSTOX_BASE_URL` (existing) — set to the Upstox sandbox URL when mirror is on (sandbox URL TBD by user during their app provisioning)
- `UPSTOX_ACCESS_TOKEN` (existing) — sandbox app's access token when mirror is on (separate from live-money token)
- `UPSTOX_API_KEY` / `UPSTOX_API_SECRET` (existing) — sandbox app's credentials

## Data flow

### Open

1. Brain emits `BrainCall`.
2. `instant_emit_job` (or option / commodity / proactive variant) commits a `PaperTrade` row to the local DB.
3. The job calls `paper_broker.mirror_open(trade)`.
4. The mirror checks env, builds params, fires `upstox_client.place_order(...)`, records the outcome in `sandbox_orders`.
5. The original job continues (e.g. sends instant email) — independent of mirror outcome.

### Close

1. `mark_to_market_job` (15:35 IST) iterates open trades, calls `evaluate_exit` / `evaluate_exit_option`.
2. When an exit triggers (target / stop / time), the local trade is marked closed and committed.
3. The exit path calls `paper_broker.mirror_close(trade, exit_reason)`.
4. Same shape as open: build params (opposite direction), fire order, record outcome.

### Asset-class behavior summary

| `paper_trade.asset_class` | Mirror behavior |
|---|---|
| `equity` (NSE/BSE shares) | Mirrored — instrument_key from ticker, qty from `trade.quantity` |
| `option` with non-MCX underlying (NIFTY/BANKNIFTY) | Mirrored — chain lookup by underlying+strike+expiry+CE/PE |
| `option` with MCX_* underlying | Mirrored, best-effort — sandbox may reject; failure logged |
| `mf` | Silent skip — no SandboxOrder row written |
| Bare commodity ticker (`MCX_GOLD` etc., `asset_class='equity'` per current schema quirk) | Silent skip — `_build_open_params` detects `MCX_*` ticker on equity rows and returns `None` |

## Error handling

Three failure categories, all best-effort:

### 1. Mirror disabled or asset class not mirrorable (MF, bare commodity)

- `_should_mirror()` returns False, OR `_build_open_params()` returns None.
- Action: silent return. **No `SandboxOrder` row, no log noise.** These aren't failures — they're "not mirrored by design."

### 2. Upstox API failure (network, 4xx/5xx, auth expired, rate limit, bad instrument key)

- The HTTP call raises or returns a non-2xx.
- Action: catch, log a `WARNING` with the trade_id and reason, write `SandboxOrder(status='error', error_msg=...)`, return.
- **Local trade is NOT rolled back.**

### 3. Unexpected exception inside `paper_broker` itself (payload bug, schema mismatch, etc.)

- A bare `except Exception` at the top of `mirror_open` / `mirror_close` catches anything we didn't anticipate.
- Action: log `EXCEPTION` with traceback, best-effort write a `SandboxOrder(status='error', error_msg=str(e))` if the DB session is still alive, return.
- **Never propagates to the caller.**

### Auth expiry

The existing `upstox_client._headers()` already returns `None` and logs `"AUTH FAILED — run upstox_login"` when the token is missing. `place_order` inherits that — fail fast with a clean `auth_missing` `error_msg` instead of confusing 401s.

### Visibility

- **Failed mirrors**: `SELECT * FROM sandbox_orders WHERE status='error' ORDER BY created_at DESC`.
- **Daily digest**: gains one new line — `"Sandbox mirror: X sent, Y errors today"`. Only shown when `BROKER_MIRROR_ENABLED=1`. Otherwise omitted entirely.
- **No failure emails**: silent failures by design, since they don't affect actual trading decisions.

## Testing

### Unit tests for `src/broker/paper_broker.py`

- mirror disabled (env unset / `"0"`) → no `SandboxOrder` row, no Upstox call
- `asset_class='mf'` → silent skip, no `SandboxOrder` row
- bare MCX commodity ticker (`MCX_GOLD` etc., asset_class='equity') → silent skip, no `SandboxOrder` row
- mirror enabled + Upstox returns success → `SandboxOrder.status='sent'` with `upstox_order_id`
- mirror enabled + Upstox raises → `SandboxOrder.status='error'` with `error_msg`, no exception propagates
- mirror enabled + Upstox returns `None` (e.g. auth missing) → `SandboxOrder.status='error'` with `auth_missing` reason
- mirror enabled + payload-builder bug (e.g. missing `option_strike` on an option trade) → caught by outer except, `SandboxOrder.status='error'` with traceback summary
- `_build_open_params(equity_trade)` → correct `instrument_key`, `qty == trade.quantity`, `transaction_type` matches `trade.direction`
- `_build_open_params(option_trade)` → correct `instrument_key` from underlying+strike+expiry+CE/PE, `qty == trade.option_lots * trade.option_lot_size`
- `_build_close_params(trade)` → opposite `transaction_type` from open, same instrument and quantity

### Unit tests for `src/broker/upstox_client.place_order(...)`

- happy path (200 OK) → posts correct payload, returns parsed dict including `order_id`
- 401 → returns `None`, logs `AUTH FAILED` (mirrors existing client style)
- non-2xx (e.g. 400 with error JSON) → returns `None`, logs `WARNING` with status + body
- network exception → returns `None`, logs `WARNING`
- missing `UPSTOX_ACCESS_TOKEN` → returns `None` immediately, logs `no access token`

### Integration test (`tests/integration/test_sandbox_mirror_e2e.py`)

- monkeypatch `upstox_client.place_order` to a stub
- run `instant_emit_job` with one fake high-conviction equity `BrainCall` and `BROKER_MIRROR_ENABLED=1`
- assert: local `paper_trades` row exists AND `sandbox_orders` row exists with `status='sent'`
- repeat with stub raising → local `paper_trades` row still exists, `sandbox_orders` row has `status='error'`

### Existing tests

`test_news_poll_job.py`, `test_email_sender.py`, `test_email_templates*.py`, `test_ripple_expander.py`, `test_phase2_news_poll_e2e.py` — none touch trade-lifecycle directly; the mirror hooks are no-ops when `BROKER_MIRROR_ENABLED` is unset (the test env). All existing tests must stay green.

## Migration / rollout

1. Implementation lands behind `BROKER_MIRROR_ENABLED` (default off). All existing behavior unchanged.
2. The user provisions a separate Upstox sandbox developer app, generates `UPSTOX_ACCESS_TOKEN` for sandbox, sets `UPSTOX_BASE_URL` to the sandbox URL, sets `BROKER_MIRROR_ENABLED=1` in `.env`.
3. Restart backend. Next BrainCall → instant_emit fires → first sandbox order placed.
4. Verify in the Upstox sandbox UI and via `SELECT * FROM sandbox_orders ORDER BY id DESC LIMIT 5;`.

No DB migration tooling exists in this project (Alembic deferred). The new `sandbox_orders` table is created automatically by SQLAlchemy `Base.metadata.create_all(...)` at startup, consistent with how every other table in this codebase is added.

## Known gaps and follow-ups

- **MCX option support in sandbox is unverified.** First MCX commodity option emit will reveal whether Upstox sandbox accepts the order. If it errors, the local trade still lives; we'll either fix the integration in a follow-up or document the gap permanently.
- **Single-stock option translation (Spec 2)** is the natural next step. Once it ships, single-stock option trades automatically flow through the mirror without further work.
- **Retry queue** can be added later if the failure rate proves meaningful in practice.
- **Cash/position drift** between local and sandbox is not policed. If the user manually places orders in the sandbox UI, the two views will diverge — that's accepted.
