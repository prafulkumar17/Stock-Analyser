# Upstox Sandbox Mirror Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mirror every paper-trade open and close to Upstox sandbox via market orders, best-effort, so the user can see the brain's portfolio in the Upstox app. Local DB stays the source of truth.

**Architecture:** A new `src/broker/paper_broker.py` exposes `mirror_open(trade)` and `mirror_close(trade, exit_reason)` — best-effort wrappers called immediately after every `db.commit()` in trade-lifecycle code paths. Each call resolves the trade into Upstox order params, invokes a new `upstox_client.place_order(...)`, and records the outcome (sent or error) in a new `sandbox_orders` event-log table. Behavior is gated on `BROKER_MIRROR_ENABLED` env var (default off). Local trades are never rolled back due to mirror failures.

**Tech Stack:** Python 3.14 (project venv), SQLAlchemy, FastAPI/uvicorn, APScheduler, httpx, respx (HTTP mocking in tests), pytest. Existing project conventions throughout — match `src/broker/upstox_client.py` style for the new HTTP method and `src/data/database.py` style for the new model.

**Spec:** `docs/superpowers/specs/2026-05-08-upstox-sandbox-mirror-design.md`

---

## File Structure

**New files:**
- `src/broker/paper_broker.py` — mirror_open / mirror_close + helpers
- `src/broker/instruments.py` — equity ticker → instrument_key resolver (Upstox instruments file)
- `tests/unit/test_paper_broker.py`
- `tests/unit/test_upstox_place_order.py`
- `tests/unit/test_instruments.py`
- `tests/integration/test_sandbox_mirror_e2e.py`

**Modified files (one-line additions where noted):**
- `src/data/database.py` — add `SandboxOrder` model
- `src/broker/upstox_client.py` — add `place_order(...)` function
- `src/notifier/ledger.py` — add `mirror_open` call in `open_trade`; add `mirror_close` calls in `evaluate_exit` and `close_for_reverse`
- `src/options/translation_job.py` — add `mirror_open` after PaperTrade commit
- `src/options/proactive_job.py` — add `mirror_open` in `_emit_leg`
- `src/options/commodity_job.py` — add `mirror_open` after PaperTrade commit
- `src/options/ledger_helpers.py` — add `mirror_close` in `evaluate_exit_option` close path
- `src/notifier/jobs.py` — daily digest: gather sandbox stats and pass to renderer
- `src/notifier/email_templates.py` — daily digest: render the new "Sandbox mirror" line
- `tests/unit/test_news_poll_job.py` — none (existing assertions stay green; mirror is a no-op when disabled)
- `.env.example` — document `BROKER_MIRROR_ENABLED` and the sandbox URL pattern
- `docs/setup-upstox.md` — append sandbox-mode setup section

---

### Task 1: Add `SandboxOrder` model and `sandbox_orders` table

**Files:**
- Modify: `src/data/database.py` — append a new model class
- Test: `tests/unit/test_database_sandbox_orders.py` (new file)

- [ ] **Step 1.1: Write the failing test**

Create `tests/unit/test_database_sandbox_orders.py`:

```python
"""Tests for the SandboxOrder model."""
from src.data.database import SandboxOrder


def test_sandbox_order_can_be_inserted_and_queried(in_memory_db):
    row = SandboxOrder(
        trade_id=1,
        action="open",
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
        status="sent",
        upstox_order_id="abc-123",
    )
    in_memory_db.add(row)
    in_memory_db.commit()

    fetched = in_memory_db.query(SandboxOrder).first()
    assert fetched.trade_id == 1
    assert fetched.action == "open"
    assert fetched.instrument_key == "NSE_EQ|INE002A01018"
    assert fetched.quantity == 10
    assert fetched.transaction_type == "BUY"
    assert fetched.status == "sent"
    assert fetched.upstox_order_id == "abc-123"
    assert fetched.error_msg is None
    assert fetched.created_at is not None


def test_sandbox_order_error_row_has_no_upstox_order_id(in_memory_db):
    row = SandboxOrder(
        trade_id=2,
        action="close",
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="SELL",
        status="error",
        error_msg="HTTP 401 from Upstox",
    )
    in_memory_db.add(row)
    in_memory_db.commit()

    fetched = in_memory_db.query(SandboxOrder).filter_by(status="error").first()
    assert fetched.upstox_order_id is None
    assert fetched.error_msg == "HTTP 401 from Upstox"
```

- [ ] **Step 1.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_database_sandbox_orders.py -v
```

Expected: `ImportError: cannot import name 'SandboxOrder' from 'src.data.database'`.

- [ ] **Step 1.3: Add the model**

In `src/data/database.py`, after the last existing model class, add:

```python
class SandboxOrder(Base):
    """Append-only event log of Upstox sandbox order attempts.

    One row per mirror_open / mirror_close call. status is 'sent' or 'error'.
    Failed mirrors live here for triage; we never auto-retry (best-effort by design).
    """
    __tablename__ = "sandbox_orders"

    id = Column(Integer, primary_key=True, index=True)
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

- [ ] **Step 1.4: Run test to verify it passes**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_database_sandbox_orders.py -v
```

Expected: `2 passed`.

- [ ] **Step 1.5: Commit**

```
git add src/data/database.py tests/unit/test_database_sandbox_orders.py
git commit -m "feat(broker): add SandboxOrder event-log model"
```

---

### Task 2: Add `place_order` to upstox_client

**Files:**
- Modify: `src/broker/upstox_client.py` — append `place_order` function
- Test: `tests/unit/test_upstox_place_order.py` (new file)

- [ ] **Step 2.1: Write the failing test**

Create `tests/unit/test_upstox_place_order.py`:

```python
"""Tests for upstox_client.place_order."""
import os
from unittest.mock import patch

import httpx
import pytest
import respx

from src.broker.upstox_client import place_order


@pytest.fixture(autouse=True)
def _set_token():
    with patch.dict(os.environ, {
        "UPSTOX_ACCESS_TOKEN": "test-token",
        "UPSTOX_BASE_URL": "https://api-sandbox.upstox.com",
    }):
        yield


@respx.mock
def test_place_order_happy_path_returns_parsed_dict():
    route = respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(200, json={
            "status": "success",
            "data": {"order_id": "abc-123"},
        })
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )

    assert result == {"status": "success", "data": {"order_id": "abc-123"}}
    assert route.called
    sent = route.calls.last.request
    assert sent.headers["Authorization"] == "Bearer test-token"
    body = sent.read().decode()
    assert '"instrument_token":"NSE_EQ|INE002A01018"' in body or \
           '"instrument_token": "NSE_EQ|INE002A01018"' in body
    assert '"quantity":10' in body or '"quantity": 10' in body
    assert '"transaction_type":"BUY"' in body or '"transaction_type": "BUY"' in body
    assert '"order_type":"MARKET"' in body or '"order_type": "MARKET"' in body


@respx.mock
def test_place_order_returns_none_on_401():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(401, json={"error": "auth"})
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )
    assert result is None


@respx.mock
def test_place_order_returns_none_on_4xx():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        return_value=httpx.Response(400, json={"error": "bad instrument"})
    )

    result = place_order(
        instrument_key="NSE_EQ|BAD",
        quantity=1,
        transaction_type="BUY",
    )
    assert result is None


@respx.mock
def test_place_order_returns_none_on_network_error():
    respx.post("https://api-sandbox.upstox.com/v2/order/place").mock(
        side_effect=httpx.ConnectError("boom")
    )

    result = place_order(
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
    )
    assert result is None


def test_place_order_returns_none_when_token_missing():
    with patch.dict(os.environ, {"UPSTOX_ACCESS_TOKEN": ""}, clear=False):
        result = place_order(
            instrument_key="NSE_EQ|INE002A01018",
            quantity=10,
            transaction_type="BUY",
        )
        assert result is None
```

- [ ] **Step 2.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_upstox_place_order.py -v
```

Expected: `ImportError: cannot import name 'place_order'`.

- [ ] **Step 2.3: Implement `place_order`**

Append to `src/broker/upstox_client.py`:

```python
def place_order(
    instrument_key: str,
    quantity: int,
    transaction_type: str,
    *,
    product: str = "I",
    order_type: str = "MARKET",
    validity: str = "DAY",
) -> Optional[dict]:
    """
    POST /v2/order/place — places a single order against the configured base URL.

    Returns the parsed response dict on HTTP 2xx, or None on any failure
    (no token, network error, non-2xx, malformed JSON). Never raises.

    Used by paper_broker.mirror_open / mirror_close. Caller decides whether
    to point UPSTOX_BASE_URL at sandbox or production.
    """
    headers = _headers()
    if headers is None:
        return None
    body = {
        "instrument_token": instrument_key,
        "quantity": quantity,
        "transaction_type": transaction_type,
        "product": product,
        "order_type": order_type,
        "validity": validity,
        "price": 0,
        "trigger_price": 0,
        "disclosed_quantity": 0,
        "is_amo": False,
    }
    try:
        resp = httpx.post(
            f"{_base_url()}/v2/order/place",
            headers={**headers, "Content-Type": "application/json"},
            json=body,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED on place_order — run upstox_login")
            return None
        if resp.status_code // 100 != 2:
            logger.warning(
                "[upstox_client] place_order non-2xx: %s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        return resp.json()
    except Exception as e:
        logger.warning("[upstox_client] place_order error: %s", e)
        return None
```

- [ ] **Step 2.4: Run test to verify it passes**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_upstox_place_order.py -v
```

Expected: `5 passed`.

- [ ] **Step 2.5: Commit**

```
git add src/broker/upstox_client.py tests/unit/test_upstox_place_order.py
git commit -m "feat(broker): add place_order to upstox_client"
```

---

### Task 3: Equity ticker → instrument_key resolver

**Files:**
- Create: `src/broker/instruments.py`
- Test: `tests/unit/test_instruments.py`

Upstox publishes daily instruments at `https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz`. We download once per day and cache in-memory. For Phase 1 we only resolve NSE Equity (`NSE_EQ|INE...`) since that's all we need.

- [ ] **Step 3.1: Write the failing test**

Create `tests/unit/test_instruments.py`:

```python
"""Tests for the equity ticker -> instrument_key resolver."""
from unittest.mock import patch

from src.broker import instruments


_FAKE_INSTRUMENTS = [
    {"segment": "NSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "NSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_EQ", "tradingsymbol": "TCS",
     "instrument_key": "NSE_EQ|INE467B01029", "name": "Tata Consultancy"},
    {"segment": "BSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "BSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_INDEX", "tradingsymbol": "NIFTY 50",
     "instrument_key": "NSE_INDEX|Nifty 50"},
]


def setup_function(_):
    instruments._reset_cache_for_tests()


def test_resolve_strips_ns_suffix_and_finds_nse_equity():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("RELIANCE.NS")
        assert key == "NSE_EQ|INE002A01018"


def test_resolve_strips_bo_suffix_and_finds_bse_equity():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("RELIANCE.BO")
        assert key == "BSE_EQ|INE002A01018"


def test_resolve_unknown_ticker_returns_none():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("DOESNOTEXIST.NS")
        assert key is None


def test_resolve_caches_by_day(monkeypatch):
    calls = {"n": 0}

    def fake_fetch():
        calls["n"] += 1
        return _FAKE_INSTRUMENTS

    monkeypatch.setattr(instruments, "_fetch_instruments", fake_fetch)
    instruments.equity_instrument_key("TCS.NS")
    instruments.equity_instrument_key("RELIANCE.NS")
    instruments.equity_instrument_key("TCS.NS")
    assert calls["n"] == 1


def test_resolve_returns_none_when_fetch_fails(monkeypatch):
    monkeypatch.setattr(instruments, "_fetch_instruments", lambda: None)
    key = instruments.equity_instrument_key("RELIANCE.NS")
    assert key is None


def test_resolve_skips_non_equity_segments():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        # NSE_INDEX entry should NOT be returned as an equity key
        key = instruments.equity_instrument_key("NIFTY")
        assert key is None
```

- [ ] **Step 3.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_instruments.py -v
```

Expected: `ImportError: No module named 'src.broker.instruments'`.

- [ ] **Step 3.3: Implement the resolver**

Create `src/broker/instruments.py`:

```python
"""
Equity ticker -> Upstox instrument_key resolver.

Upstox publishes a daily JSON.gz of all instruments at the URL below. We
download once per UTC day, build a {(segment, tradingsymbol): instrument_key}
map, and answer lookups from cache. Only NSE_EQ and BSE_EQ segments are
exposed (Phase 1 scope: equity orders only). Index/option keys live elsewhere.
"""
import gzip
import io
import json
import logging
from datetime import date
from typing import Optional

import httpx


logger = logging.getLogger(__name__)


_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
)


# Cache: (date, ticker_with_suffix) -> instrument_key (or None for negative cache)
# We keep a single per-day map of all keys, plus a guard on the load date.
_LOADED_DATE: Optional[date] = None
_KEY_BY_TICKER: dict[str, str] = {}


def _reset_cache_for_tests() -> None:
    """Clear caches between tests."""
    global _LOADED_DATE, _KEY_BY_TICKER
    _LOADED_DATE = None
    _KEY_BY_TICKER = {}


def _fetch_instruments() -> Optional[list[dict]]:
    """
    Download and parse the Upstox instruments dump. Returns a list of dicts
    or None on any failure.
    """
    try:
        resp = httpx.get(_INSTRUMENTS_URL, timeout=30.0)
        resp.raise_for_status()
        with gzip.GzipFile(fileobj=io.BytesIO(resp.content)) as f:
            return json.load(f)
    except Exception as e:
        logger.warning("[instruments] failed to fetch: %s", e)
        return None


def _ensure_loaded() -> bool:
    """Lazily load today's instruments file. Returns True if cache is ready."""
    global _LOADED_DATE, _KEY_BY_TICKER
    today = date.today()
    if _LOADED_DATE == today and _KEY_BY_TICKER:
        return True

    rows = _fetch_instruments()
    if rows is None:
        return False

    new_map: dict[str, str] = {}
    for r in rows:
        segment = r.get("segment")
        tsym = r.get("tradingsymbol")
        ikey = r.get("instrument_key")
        if not (segment and tsym and ikey):
            continue
        if segment == "NSE_EQ":
            new_map[f"{tsym}.NS"] = ikey
        elif segment == "BSE_EQ":
            new_map[f"{tsym}.BO"] = ikey

    _KEY_BY_TICKER = new_map
    _LOADED_DATE = today
    return True


def equity_instrument_key(ticker: str) -> Optional[str]:
    """
    Resolve an exchange ticker to an Upstox instrument_key for equity orders.

    Examples:
      RELIANCE.NS -> NSE_EQ|INE002A01018
      RELIANCE.BO -> BSE_EQ|INE002A01018
      Unknown / non-equity ticker -> None
    """
    if not _ensure_loaded():
        return None
    return _KEY_BY_TICKER.get(ticker)
```

- [ ] **Step 3.4: Run test to verify it passes**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_instruments.py -v
```

Expected: `6 passed`.

- [ ] **Step 3.5: Commit**

```
git add src/broker/instruments.py tests/unit/test_instruments.py
git commit -m "feat(broker): equity ticker -> instrument_key resolver"
```

---

### Task 4: Option instrument_key resolver

**Files:**
- Modify: `src/options/chain_fetcher.py` — add `option_instrument_key` helper
- Test: extend `tests/unit/test_chain_fetcher.py` (or create `tests/unit/test_chain_fetcher_instrument_key.py` if the existing file has heavy fixtures)

For options, the per-strike instrument_key is embedded in the chain JSON Upstox returns. We extract it from the cached chain.

- [ ] **Step 4.1: Write the failing test**

Create `tests/unit/test_chain_fetcher_instrument_key.py`:

```python
"""Tests for option_instrument_key — resolve a contract to its Upstox key."""
from datetime import date
from unittest.mock import patch

from src.options import chain_fetcher


_FAKE_CHAIN = {
    "data": [
        {
            "strike_price": 25000,
            "call_options": {"instrument_key": "NSE_FO|54321"},
            "put_options":  {"instrument_key": "NSE_FO|54322"},
        },
        {
            "strike_price": 25100,
            "call_options": {"instrument_key": "NSE_FO|54323"},
            "put_options":  {"instrument_key": "NSE_FO|54324"},
        },
    ]
}


def setup_function(_):
    chain_fetcher._SPOT_CACHE.clear()
    chain_fetcher._EXPIRY_CACHE.clear()
    chain_fetcher._CHAIN_CACHE.clear()


def test_option_instrument_key_returns_call_key():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 25000, expiry, "CE")
        assert key == "NSE_FO|54321"


def test_option_instrument_key_returns_put_key():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 25100, expiry, "PE")
        assert key == "NSE_FO|54324"


def test_option_instrument_key_unknown_strike_returns_none():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry",
                      return_value=_FAKE_CHAIN):
        key = chain_fetcher.option_instrument_key("NIFTY", 99999, expiry, "CE")
        assert key is None


def test_option_instrument_key_unknown_underlying_returns_none():
    expiry = date(2026, 5, 28)
    key = chain_fetcher.option_instrument_key("UNKNOWN", 25000, expiry, "CE")
    assert key is None


def test_option_instrument_key_returns_none_when_chain_fetch_fails():
    expiry = date(2026, 5, 28)
    with patch.object(chain_fetcher, "get_chain_for_expiry", return_value=None):
        key = chain_fetcher.option_instrument_key("NIFTY", 25000, expiry, "CE")
        assert key is None
```

- [ ] **Step 4.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_chain_fetcher_instrument_key.py -v
```

Expected: `AttributeError: module ... has no attribute 'option_instrument_key'`.

- [ ] **Step 4.3: Implement `option_instrument_key`**

Append to `src/options/chain_fetcher.py`:

```python
def option_instrument_key(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[str]:
    """
    Resolve a specific option contract to its Upstox instrument_key.

    Reads from the same chain payload used by get_option_premium. Returns
    None if the underlying is not mapped, the chain fetch fails, or the
    requested strike is not present.

    `option_type` is 'CE' (call) or 'PE' (put).
    """
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    chain = get_chain_for_expiry(instrument, expiry)
    if chain is None:
        return None
    side_key = "call_options" if option_type == "CE" else "put_options"
    for row in chain.get("data", []):
        if row.get("strike_price") == strike:
            return (row.get(side_key) or {}).get("instrument_key")
    return None
```

- [ ] **Step 4.4: Run test to verify it passes**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_chain_fetcher_instrument_key.py -v
```

Expected: `5 passed`.

- [ ] **Step 4.5: Commit**

```
git add src/options/chain_fetcher.py tests/unit/test_chain_fetcher_instrument_key.py
git commit -m "feat(options): expose option_instrument_key from chain"
```

---

### Task 5: `paper_broker._build_open_params` / `_build_close_params`

**Files:**
- Create: `src/broker/paper_broker.py`
- Test: `tests/unit/test_paper_broker.py`

These pure functions translate a `PaperTrade` row into Upstox order params. No I/O, no DB writes — pure logic, easy to unit test.

- [ ] **Step 5.1: Write the failing test (params builders)**

Create `tests/unit/test_paper_broker.py`:

```python
"""Tests for paper_broker — open/close param builders + mirror wrappers."""
from datetime import date
from unittest.mock import patch

import pytest

from src.broker import paper_broker
from src.data.database import PaperTrade


def _equity_trade(ticker="RELIANCE.NS", direction="BUY", quantity=10):
    return PaperTrade(
        trade_id=1, call_id="c1", ticker=ticker,
        direction=direction, asset_class="equity",
        quantity=quantity, entry_price=2500.0, notional_inr=25000.0,
        status="open",
    )


def _option_trade(
    underlying="NIFTY", strike=25000, option_type="CE",
    expiry=None, lots=1, lot_size=50, direction="BUY",
):
    return PaperTrade(
        trade_id=2, call_id="c2", ticker=f"{underlying}-{strike}-{option_type}",
        direction=direction, asset_class="option",
        option_underlying=underlying, option_strike=strike,
        option_type=option_type, option_expiry=expiry or date(2026, 5, 28),
        option_lots=lots, option_lot_size=lot_size,
        quantity=lots * lot_size, entry_price=76.0,
        notional_inr=lots * lot_size * 76.0, status="open",
    )


def _mf_trade():
    return PaperTrade(
        trade_id=3, call_id="c3", ticker="0P0000XW9C.BO",
        direction="BUY", asset_class="mf", mf_scheme_code="100123",
        quantity=100, entry_price=120.0, notional_inr=12000.0, status="open",
    )


def _bare_commodity_trade():
    return PaperTrade(
        trade_id=4, call_id="c4", ticker="MCX_GOLD",
        direction="BUY", asset_class="equity",  # quirk: bare commodity stored as equity
        quantity=1, entry_price=72000.0, notional_inr=72000.0, status="open",
    )


def test_build_open_params_equity_resolves_instrument_key():
    trade = _equity_trade()
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_open_params(trade)
    assert p == {
        "instrument_key": "NSE_EQ|INE002A01018",
        "quantity": 10,
        "transaction_type": "BUY",
    }


def test_build_open_params_equity_returns_none_when_unresolved():
    trade = _equity_trade(ticker="OBSCURE.NS")
    with patch("src.broker.paper_broker.equity_instrument_key", return_value=None):
        assert paper_broker._build_open_params(trade) is None


def test_build_open_params_option_resolves_via_chain():
    trade = _option_trade()
    with patch("src.broker.paper_broker.option_instrument_key",
               return_value="NSE_FO|54321"):
        p = paper_broker._build_open_params(trade)
    assert p == {
        "instrument_key": "NSE_FO|54321",
        "quantity": 50,
        "transaction_type": "BUY",
    }


def test_build_open_params_option_returns_none_when_unresolved():
    trade = _option_trade()
    with patch("src.broker.paper_broker.option_instrument_key", return_value=None):
        assert paper_broker._build_open_params(trade) is None


def test_build_open_params_skips_mf():
    assert paper_broker._build_open_params(_mf_trade()) is None


def test_build_open_params_skips_bare_commodity():
    assert paper_broker._build_open_params(_bare_commodity_trade()) is None


def test_build_close_params_flips_direction():
    trade = _equity_trade(direction="BUY")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_close_params(trade)
    assert p["transaction_type"] == "SELL"  # opposite of BUY
    assert p["quantity"] == 10
    assert p["instrument_key"] == "NSE_EQ|INE002A01018"


def test_build_close_params_sell_becomes_buy():
    trade = _equity_trade(direction="SELL")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_close_params(trade)
    assert p["transaction_type"] == "BUY"


def test_build_close_params_skips_mf():
    assert paper_broker._build_close_params(_mf_trade()) is None
```

- [ ] **Step 5.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_paper_broker.py -v
```

Expected: `ImportError: No module named 'src.broker.paper_broker'`.

- [ ] **Step 5.3: Implement param builders**

Create `src/broker/paper_broker.py`:

```python
"""
Best-effort mirror of paper trades to Upstox sandbox.

Public surface:
  - mirror_open(trade)          — call after committing a new PaperTrade
  - mirror_close(trade, reason) — call after closing a PaperTrade

Both functions read BROKER_MIRROR_ENABLED, place a market order against the
Upstox endpoint configured by UPSTOX_BASE_URL, and record the outcome in the
sandbox_orders table. They never raise — failures stay inside.

The local PaperTrade row is the source of truth; this module never modifies
the trade itself.
"""
import logging
import os
from typing import Optional

from sqlalchemy.orm import Session

from src.broker import upstox_client
from src.broker.instruments import equity_instrument_key
from src.data.database import PaperTrade, SandboxOrder, SessionLocal
from src.options.chain_fetcher import option_instrument_key


logger = logging.getLogger(__name__)


def _should_mirror() -> bool:
    return os.getenv("BROKER_MIRROR_ENABLED", "0") == "1"


def _flip(direction: str) -> str:
    return "SELL" if direction.upper() == "BUY" else "BUY"


def _is_mirrorable_equity(trade: PaperTrade) -> bool:
    """asset_class='equity' and the ticker is a real exchange ticker, not MCX_*."""
    if trade.asset_class != "equity":
        return False
    if (trade.ticker or "").startswith("MCX_"):
        return False
    return True


def _build_open_params(trade: PaperTrade) -> Optional[dict]:
    """Translate a freshly-opened PaperTrade into Upstox order params, or None."""
    if _is_mirrorable_equity(trade):
        ikey = equity_instrument_key(trade.ticker)
        if ikey is None:
            return None
        return {
            "instrument_key": ikey,
            "quantity": int(trade.quantity or 0),
            "transaction_type": (trade.direction or "").upper(),
        }
    if trade.asset_class == "option":
        ikey = option_instrument_key(
            trade.option_underlying, trade.option_strike,
            trade.option_expiry, trade.option_type,
        )
        if ikey is None:
            return None
        qty = int((trade.option_lots or 0) * (trade.option_lot_size or 0))
        if qty <= 0:
            return None
        return {
            "instrument_key": ikey,
            "quantity": qty,
            "transaction_type": (trade.direction or "").upper(),
        }
    return None  # mf, or anything else, is not mirrored


def _build_close_params(trade: PaperTrade) -> Optional[dict]:
    """Same as open, but flip the transaction_type."""
    base = _build_open_params(trade)
    if base is None:
        return None
    return {**base, "transaction_type": _flip(base["transaction_type"])}
```

- [ ] **Step 5.4: Run test to verify param-builder tests pass**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_paper_broker.py -v -k "build_"
```

Expected: `9 passed` (all `test_build_*` tests).

- [ ] **Step 5.5: Commit**

```
git add src/broker/paper_broker.py tests/unit/test_paper_broker.py
git commit -m "feat(broker): paper_broker open/close param builders"
```

---

### Task 6: `mirror_open` and `mirror_close` (best-effort wrappers)

**Files:**
- Modify: `src/broker/paper_broker.py` — add `mirror_open` and `mirror_close`
- Modify: `tests/unit/test_paper_broker.py` — add wrapper tests

- [ ] **Step 6.1: Write the failing tests**

Append to `tests/unit/test_paper_broker.py`:

```python
def test_mirror_open_no_op_when_disabled(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    called = {"n": 0}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: called.__setitem__("n", called["n"] + 1) or {})

    paper_broker.mirror_open(_equity_trade())

    assert called["n"] == 0
    assert in_memory_db.query(SandboxOrder).count() == 0


def test_mirror_open_skips_mf_silently(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    called = {"n": 0}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: called.__setitem__("n", called["n"] + 1) or {})

    paper_broker.mirror_open(_mf_trade())

    assert called["n"] == 0
    assert in_memory_db.query(SandboxOrder).count() == 0


def test_mirror_open_records_sent_on_success(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "abc"}})

    trade = _equity_trade()
    paper_broker.mirror_open(trade)

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "sent"
    assert rows[0].action == "open"
    assert rows[0].upstox_order_id == "abc"
    assert rows[0].instrument_key == "NSE_EQ|INE002A01018"
    assert rows[0].quantity == 10
    assert rows[0].transaction_type == "BUY"


def test_mirror_open_records_error_on_none_response(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: None)

    paper_broker.mirror_open(_equity_trade())

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "error"
    assert rows[0].upstox_order_id is None
    assert rows[0].error_msg is not None
    assert "place_order returned None" in rows[0].error_msg


def test_mirror_open_records_error_on_exception(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")

    def raising(**kw):
        raise RuntimeError("boom")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        raising)

    # Must NOT raise
    paper_broker.mirror_open(_equity_trade())

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "error"
    assert "boom" in (rows[0].error_msg or "")


def test_mirror_close_uses_opposite_transaction_type(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    captured = {}
    def fake_place(**kw):
        captured.update(kw)
        return {"data": {"order_id": "xyz"}}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        fake_place)

    trade = _equity_trade(direction="BUY")
    paper_broker.mirror_close(trade, exit_reason="target_hit")

    assert captured["transaction_type"] == "SELL"
    rows = in_memory_db.query(SandboxOrder).all()
    assert rows[0].action == "close"
    assert rows[0].transaction_type == "SELL"
    assert rows[0].status == "sent"
```

- [ ] **Step 6.2: Run tests to verify they fail**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_paper_broker.py -v -k "mirror_"
```

Expected: `AttributeError: module 'src.broker.paper_broker' has no attribute 'mirror_open'`.

- [ ] **Step 6.3: Implement `mirror_open` and `mirror_close`**

Append to `src/broker/paper_broker.py`:

```python
def _record(
    db: Session, *, trade: PaperTrade, action: str, params: dict,
    status: str, upstox_order_id: Optional[str] = None,
    error_msg: Optional[str] = None,
) -> None:
    try:
        db.add(SandboxOrder(
            trade_id=trade.trade_id,
            action=action,
            instrument_key=params["instrument_key"],
            quantity=params["quantity"],
            transaction_type=params["transaction_type"],
            status=status,
            upstox_order_id=upstox_order_id,
            error_msg=error_msg,
        ))
        db.commit()
    except Exception as e:
        logger.exception("[paper_broker] failed to record SandboxOrder: %s", e)


def _mirror(action: str, trade: PaperTrade, params: dict) -> None:
    """Common path: call upstox, write SandboxOrder, swallow all errors."""
    db = SessionLocal()
    try:
        try:
            resp = upstox_client.place_order(
                instrument_key=params["instrument_key"],
                quantity=params["quantity"],
                transaction_type=params["transaction_type"],
            )
        except Exception as e:
            logger.warning(
                "[paper_broker] %s mirror raised for trade %s: %s",
                action, trade.trade_id, e,
            )
            _record(db, trade=trade, action=action, params=params,
                    status="error", error_msg=str(e))
            return

        if resp is None:
            _record(db, trade=trade, action=action, params=params,
                    status="error",
                    error_msg="place_order returned None (auth/network/4xx)")
            return

        order_id = (resp.get("data") or {}).get("order_id")
        _record(db, trade=trade, action=action, params=params,
                status="sent", upstox_order_id=order_id)
    finally:
        db.close()


def mirror_open(trade: PaperTrade) -> None:
    """
    Best-effort: place an open order in Upstox sandbox for this trade.
    Never raises. Silent no-op when mirror is disabled or asset class is
    not mirrorable (mf, bare MCX commodity ticker).
    """
    if not _should_mirror():
        return
    try:
        params = _build_open_params(trade)
    except Exception as e:
        logger.exception("[paper_broker] open params build failed: %s", e)
        return
    if params is None:
        return
    _mirror("open", trade, params)


def mirror_close(trade: PaperTrade, exit_reason: str) -> None:
    """
    Best-effort: place a close order in Upstox sandbox for this trade.
    Same shape as mirror_open but transaction_type is flipped.
    `exit_reason` is logged but not stored on the order row (column-light by design).
    """
    if not _should_mirror():
        return
    try:
        params = _build_close_params(trade)
    except Exception as e:
        logger.exception("[paper_broker] close params build failed: %s", e)
        return
    if params is None:
        return
    logger.info(
        "[paper_broker] mirror_close trade=%s reason=%s",
        trade.trade_id, exit_reason,
    )
    _mirror("close", trade, params)
```

- [ ] **Step 6.4: Run all paper_broker tests**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_paper_broker.py -v
```

Expected: all tests in the file pass.

- [ ] **Step 6.5: Commit**

```
git add src/broker/paper_broker.py tests/unit/test_paper_broker.py
git commit -m "feat(broker): mirror_open / mirror_close best-effort wrappers"
```

---

### Task 7: Wire `mirror_open` into `ledger.open_trade`

**Files:**
- Modify: `src/notifier/ledger.py` — add `mirror_open` call after the open commit
- Test: `tests/integration/test_sandbox_mirror_e2e.py` (new)

- [ ] **Step 7.1: Write the failing integration test**

Create `tests/integration/test_sandbox_mirror_e2e.py`:

```python
"""End-to-end: instant_emit_job + paper_broker mirror."""
from datetime import datetime
from unittest.mock import patch

import pytest

from src.brain.schemas import Article
from src.data.database import (
    BrainCall, PaperTrade, SandboxOrder,
)
from src.notifier.ledger import PaperTradeLedger


def _seed_brain_call(db, *, ticker="RELIANCE.NS", direction="BUY",
                     conviction=0.8, tier_conflict="Confirmed"):
    call = BrainCall(
        call_id="c1", article_id="a1", ticker=ticker, direction=direction,
        entry_price="2500", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict=tier_conflict, conviction=conviction,
        ripple_chain_json="[]", source_news_json="[]",
        per_asset_snapshot_json="{}", thesis_id="t1",
        emit_market_state="open", data_freshness="fresh", hour_bucket=12345,
    )
    db.add(call); db.commit()
    return call


def test_open_trade_writes_sandbox_order_when_mirror_enabled(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "abc"}})

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)

    trades = in_memory_db.query(PaperTrade).all()
    orders = in_memory_db.query(SandboxOrder).all()
    assert len(trades) == 1
    assert len(orders) == 1
    assert orders[0].status == "sent"
    assert orders[0].action == "open"
    assert orders[0].trade_id == trades[0].trade_id


def test_open_trade_local_succeeds_when_mirror_fails(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    def raising(**kw):
        raise RuntimeError("upstox down")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        raising)

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)  # MUST NOT RAISE

    trades = in_memory_db.query(PaperTrade).all()
    orders = in_memory_db.query(SandboxOrder).all()
    assert len(trades) == 1  # local trade still committed
    assert len(orders) == 1
    assert orders[0].status == "error"


def test_open_trade_does_nothing_when_mirror_disabled(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)

    assert in_memory_db.query(PaperTrade).count() == 1
    assert in_memory_db.query(SandboxOrder).count() == 0
```

- [ ] **Step 7.2: Run test to verify they fail**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v -k "open_trade"
```

Expected: tests fail because `ledger.open_trade` does not yet call `mirror_open`.

- [ ] **Step 7.3: Add `mirror_open` call to `ledger.open_trade`**

In `src/notifier/ledger.py`, locate the `open_trade` method and add an import at the top of the file (with other imports):

```python
from src.broker import paper_broker
```

Then, immediately after the `db.commit()` that persists the new `PaperTrade` inside `open_trade`, add:

```python
paper_broker.mirror_open(new_trade)
```

(where `new_trade` is whatever local variable holds the freshly-committed `PaperTrade` row — read the existing method to find the right name).

- [ ] **Step 7.4: Run tests**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v -k "open_trade"
stockEnv\Scripts\python.exe -m pytest tests/unit/test_news_poll_job.py tests/unit/test_email_sender.py -v
```

Expected: new tests pass; existing tests stay green.

- [ ] **Step 7.5: Commit**

```
git add src/notifier/ledger.py tests/integration/test_sandbox_mirror_e2e.py
git commit -m "feat(broker): mirror open from ledger.open_trade"
```

---

### Task 8: Wire `mirror_close` into `ledger.evaluate_exit` and `close_for_reverse`

**Files:**
- Modify: `src/notifier/ledger.py` — add `mirror_close` calls in close paths
- Modify: `tests/integration/test_sandbox_mirror_e2e.py` — add close-path tests

- [ ] **Step 8.1: Write the failing tests**

Append to `tests/integration/test_sandbox_mirror_e2e.py`:

```python
def test_evaluate_exit_writes_sandbox_close_when_mirror_enabled(
    in_memory_db, monkeypatch,
):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "close-1"}})

    call = _seed_brain_call(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.open_trade(call, current_price=2500.0)

    trade = in_memory_db.query(PaperTrade).first()
    # Force a target hit by passing a price comfortably above the recorded target
    triggered = ledger.evaluate_exit(trade, current_price=trade.target_price * 1.10)
    assert triggered is True

    closes = (in_memory_db.query(SandboxOrder)
              .filter_by(action="close").all())
    assert len(closes) == 1
    assert closes[0].status == "sent"
    assert closes[0].transaction_type == "SELL"  # opposite of original BUY
```

- [ ] **Step 8.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v -k "evaluate_exit"
```

Expected: fails — no SandboxOrder with `action='close'` is being written.

- [ ] **Step 8.3: Add `mirror_close` calls**

In `src/notifier/ledger.py`:

- Inside `evaluate_exit`, after the `db.commit()` that closes a trade (i.e. when an exit is triggered), and before returning `True`, add:

  ```python
  paper_broker.mirror_close(trade, exit_reason=trade.close_reason)
  ```

- Inside `close_for_reverse`, after the commit, add:

  ```python
  paper_broker.mirror_close(open_trade, exit_reason="reverse")
  ```

  (use whatever local variable in `close_for_reverse` holds the trade being closed — read the method).

- [ ] **Step 8.4: Run tests**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v
stockEnv\Scripts\python.exe -m pytest tests/unit -q
```

Expected: all tests pass.

- [ ] **Step 8.5: Commit**

```
git add src/notifier/ledger.py tests/integration/test_sandbox_mirror_e2e.py
git commit -m "feat(broker): mirror close from ledger evaluate_exit + close_for_reverse"
```

---

### Task 9: Wire `mirror_open` into `option_translation_job` and `option_proactive_job`

**Files:**
- Modify: `src/options/translation_job.py`
- Modify: `src/options/proactive_job.py`
- Modify: `tests/integration/test_sandbox_mirror_e2e.py` — add option open test

- [ ] **Step 9.1: Write the failing test for option open mirror**

Append to `tests/integration/test_sandbox_mirror_e2e.py`:

```python
from datetime import date


def test_option_translation_emits_sandbox_open(in_memory_db, monkeypatch):
    """When the option translation job creates an option PaperTrade,
       the mirror should fire and a 'sent' SandboxOrder should land."""
    from src.options import translation_job

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.option_instrument_key",
                        lambda u, s, e, t: "NSE_FO|54321")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "opt-1"}})

    # Insert an equity BrainCall the option_translation_job will pick up.
    call = _seed_brain_call(in_memory_db, ticker="ASIANPAINT.NS",
                            conviction=0.8, tier_conflict="Confirmed")
    # The job consults sector. Stub it.
    monkeypatch.setattr(translation_job, "underlying_for_sector",
                        lambda sector: "NIFTY")
    monkeypatch.setattr(translation_job, "get_underlying_spot",
                        lambda u: 25000.0)
    monkeypatch.setattr(translation_job, "pick_expiry",
                        lambda u, h, today: date(2026, 5, 28))
    monkeypatch.setattr(translation_job, "pick_atm_strike",
                        lambda u, spot: 25000)
    monkeypatch.setattr(translation_job, "get_option_premium",
                        lambda u, s, e, t: 76.0)
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    translation_job.option_translation_job()

    options = (in_memory_db.query(PaperTrade)
                 .filter_by(asset_class="option").all())
    orders = (in_memory_db.query(SandboxOrder)
                .filter_by(action="open").all())
    assert len(options) >= 1
    assert any(o.status == "sent" for o in orders)
```

- [ ] **Step 9.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py::test_option_translation_emits_sandbox_open -v
```

Expected: fails (no SandboxOrder rows because translation_job doesn't yet call mirror_open).

- [ ] **Step 9.3: Add the import + call to `translation_job.py`**

In `src/options/translation_job.py`:

- Add at the top with the other imports:

  ```python
  from src.broker import paper_broker
  ```

- After the line that commits the new option PaperTrade (locate the `db.add(PaperTrade(...))` followed by `db.commit()` block — there's exactly one such site in this file), and before continuing the loop, add:

  ```python
  paper_broker.mirror_open(new_option_trade)
  ```

  where `new_option_trade` is whatever local variable holds the just-committed row (likely `trade` or similar — match the existing variable name).

- [ ] **Step 9.4: Add the import + call to `proactive_job.py`**

In `src/options/proactive_job.py`:

- Add at the top with the other imports:

  ```python
  from src.broker import paper_broker
  ```

- Inside `_emit_leg(...)`, after the line that commits the new PaperTrade row, and before the function returns, add:

  ```python
  paper_broker.mirror_open(new_leg)
  ```

  (use the local variable name that exists in `_emit_leg`).

- [ ] **Step 9.5: Run tests**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v
stockEnv\Scripts\python.exe -m pytest tests/unit -q
```

Expected: all green.

- [ ] **Step 9.6: Commit**

```
git add src/options/translation_job.py src/options/proactive_job.py \
        tests/integration/test_sandbox_mirror_e2e.py
git commit -m "feat(broker): mirror option opens from translation + proactive jobs"
```

---

### Task 10: Wire `mirror_open` into `commodity_option_emit_job`

**Files:**
- Modify: `src/options/commodity_job.py`

This is a one-line addition equivalent to Task 9. Commodity option closes flow through `evaluate_exit_option` (covered in Task 11), so there's no separate close hook here.

- [ ] **Step 10.1: Add the import + call**

In `src/options/commodity_job.py`:

- Add to imports:

  ```python
  from src.broker import paper_broker
  ```

- After the `db.commit()` for the new commodity option PaperTrade, add:

  ```python
  paper_broker.mirror_open(new_commodity_option)
  ```

  (use the local variable name from the existing code).

- [ ] **Step 10.2: Run all tests**

```
stockEnv\Scripts\python.exe -m pytest tests -q
```

Expected: all green. (We rely on the existing commodity_emit tests + the integration test from Task 7 for behavior — adding a one-line no-op mirror call won't break either.)

- [ ] **Step 10.3: Commit**

```
git add src/options/commodity_job.py
git commit -m "feat(broker): mirror commodity option opens"
```

---

### Task 11: Wire `mirror_close` into `evaluate_exit_option`

**Files:**
- Modify: `src/options/ledger_helpers.py`
- Modify: `tests/integration/test_sandbox_mirror_e2e.py` — add option close test

- [ ] **Step 11.1: Write the failing test**

Append to `tests/integration/test_sandbox_mirror_e2e.py`:

```python
def test_option_evaluate_exit_writes_sandbox_close(in_memory_db, monkeypatch):
    from src.options.ledger_helpers import evaluate_exit_option

    # Seed an open option trade directly
    trade = PaperTrade(
        call_id="c-opt", ticker="NIFTY-25000-CE", direction="BUY",
        asset_class="option", option_underlying="NIFTY",
        option_strike=25000, option_type="CE",
        option_expiry=date(2026, 5, 28),
        option_lots=1, option_lot_size=50,
        quantity=50, entry_price=76.0, notional_inr=3800.0,
        target_price=120.0, stop_loss=50.0,
        status="open", opened_at=datetime.utcnow(),
    )
    in_memory_db.add(trade); in_memory_db.commit()

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.option_instrument_key",
                        lambda u, s, e, t: "NSE_FO|54321")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "close-opt-1"}})

    triggered = evaluate_exit_option(in_memory_db, trade, current_premium=130.0)
    assert triggered is True

    closes = (in_memory_db.query(SandboxOrder)
              .filter_by(action="close").all())
    assert any(o.status == "sent" and o.transaction_type == "SELL"
               for o in closes)
```

- [ ] **Step 11.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py::test_option_evaluate_exit_writes_sandbox_close -v
```

Expected: fails.

- [ ] **Step 11.3: Add the call**

In `src/options/ledger_helpers.py`:

- Add to imports:

  ```python
  from src.broker import paper_broker
  ```

- Locate the `evaluate_exit_option` function. After the `db.commit()` that marks the option trade closed (the path where a target/stop/time trigger fires and the row is updated), and before returning `True`, add:

  ```python
  paper_broker.mirror_close(trade, exit_reason=trade.close_reason or "exit")
  ```

- [ ] **Step 11.4: Run tests**

```
stockEnv\Scripts\python.exe -m pytest tests/integration/test_sandbox_mirror_e2e.py -v
stockEnv\Scripts\python.exe -m pytest tests -q
```

Expected: all green.

- [ ] **Step 11.5: Commit**

```
git add src/options/ledger_helpers.py tests/integration/test_sandbox_mirror_e2e.py
git commit -m "feat(broker): mirror option closes from evaluate_exit_option"
```

---

### Task 12: Daily digest sandbox mirror summary

**Files:**
- Modify: `src/notifier/jobs.py` — `daily_digest_job` aggregates today's `sandbox_orders`
- Modify: `src/notifier/email_templates.py` — render one extra line in the digest
- Modify: existing digest tests (or add a small focused test) — `tests/unit/test_email_templates.py`

- [ ] **Step 12.1: Write the failing renderer test**

Append to `tests/unit/test_email_templates.py`:

```python
def test_daily_digest_includes_sandbox_mirror_line_when_enabled(monkeypatch):
    from datetime import date as _date
    from src.notifier.email_templates import render_daily_digest_email

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    subject, html, text = render_daily_digest_email(
        digest_date=_date(2026, 5, 8),
        calls=[], closed_trades=[], open_positions=[],
        portfolio_equity=1_000_000, realized_pnl_today=0,
        unrealized_pnl_total=0,
        sandbox_mirror_stats={"sent": 5, "error": 1},
    )
    assert "Sandbox mirror: 5 sent, 1 errors" in text
    assert "Sandbox mirror: 5 sent, 1 errors" in html


def test_daily_digest_omits_sandbox_line_when_disabled(monkeypatch):
    from datetime import date as _date
    from src.notifier.email_templates import render_daily_digest_email

    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")
    _subject, html, text = render_daily_digest_email(
        digest_date=_date(2026, 5, 8),
        calls=[], closed_trades=[], open_positions=[],
        portfolio_equity=1_000_000, realized_pnl_today=0,
        unrealized_pnl_total=0,
        sandbox_mirror_stats=None,
    )
    assert "Sandbox mirror" not in text
    assert "Sandbox mirror" not in html
```

- [ ] **Step 12.2: Run test to verify it fails**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_email_templates.py -v -k "sandbox"
```

Expected: `TypeError: render_daily_digest_email() got an unexpected keyword argument 'sandbox_mirror_stats'`.

- [ ] **Step 12.3: Add the kwarg + render block**

In `src/notifier/email_templates.py`, locate `render_daily_digest_email(...)`. Add a new keyword argument with default `None`:

```python
def render_daily_digest_email(
    *, digest_date, calls, closed_trades, open_positions,
    portfolio_equity, realized_pnl_today, unrealized_pnl_total,
    sandbox_mirror_stats=None,  # NEW
):
    ...
```

In the rendered text and HTML bodies (find the "Portfolio" or summary block), add a conditional one-liner:

```python
sandbox_line = ""
if sandbox_mirror_stats is not None:
    sent = sandbox_mirror_stats.get("sent", 0)
    err = sandbox_mirror_stats.get("error", 0)
    sandbox_line = f"Sandbox mirror: {sent} sent, {err} errors"
```

Then include `sandbox_line` in both the text body and the HTML body where it makes sense (e.g. after the portfolio P&L summary).

- [ ] **Step 12.4: Wire the stats query in `daily_digest_job`**

In `src/notifier/jobs.py`, inside `daily_digest_job`, between the existing aggregation block and the `render_daily_digest_email(...)` call, add:

```python
sandbox_stats = None
if os.getenv("BROKER_MIRROR_ENABLED") == "1":
    from src.data.database import SandboxOrder
    sent_n = (db.query(SandboxOrder)
                .filter(SandboxOrder.created_at >= start_of_day,
                        SandboxOrder.created_at <= end_of_day,
                        SandboxOrder.status == "sent")
                .count())
    err_n = (db.query(SandboxOrder)
                .filter(SandboxOrder.created_at >= start_of_day,
                        SandboxOrder.created_at <= end_of_day,
                        SandboxOrder.status == "error")
                .count())
    sandbox_stats = {"sent": sent_n, "error": err_n}
```

Then pass `sandbox_mirror_stats=sandbox_stats` to the `render_daily_digest_email(...)` call.

- [ ] **Step 12.5: Run tests**

```
stockEnv\Scripts\python.exe -m pytest tests/unit/test_email_templates.py -v
stockEnv\Scripts\python.exe -m pytest tests -q
```

Expected: all green.

- [ ] **Step 12.6: Commit**

```
git add src/notifier/jobs.py src/notifier/email_templates.py \
        tests/unit/test_email_templates.py
git commit -m "feat(broker): daily digest summarises sandbox mirror counts"
```

---

### Task 13: Documentation + .env.example

**Files:**
- Modify: `.env.example`
- Modify: `docs/setup-upstox.md`

- [ ] **Step 13.1: Update `.env.example`**

Add (or update) these lines in `.env.example`:

```
# Sandbox mirror (Spec 1: Upstox sandbox mirror, 2026-05-08).
# Set to 1 to push every paper-trade open/close to the Upstox endpoint
# configured by UPSTOX_BASE_URL. Best-effort: failures are logged in the
# sandbox_orders table; the local trade is never rolled back.
# Use a SEPARATE Upstox sandbox developer app + access token from your
# live-money setup.
BROKER_MIRROR_ENABLED=0
```

- [ ] **Step 13.2: Append a "Sandbox mode" section to `docs/setup-upstox.md`**

Add at the bottom of `docs/setup-upstox.md`:

````markdown
## Sandbox mirror (paper trading via Upstox sandbox)

To have every paper-trade open and close also placed in the Upstox **sandbox**
environment so you can see the brain's portfolio in the Upstox app:

1. Create a **separate** Upstox developer app for sandbox use at
   https://account.upstox.com/developer/apps. Use a different name from your
   live app (e.g. `stock-codd-sandbox`). Same redirect URI rules.
2. Note its API key + secret. **Do not reuse the live app's credentials.**
3. Find Upstox's sandbox base URL from their developer docs (typically
   `https://api-sandbox.upstox.com`).
4. Update `.env`:
   ```
   UPSTOX_BASE_URL=https://api-sandbox.upstox.com
   UPSTOX_API_KEY=<sandbox-app-api-key>
   UPSTOX_API_SECRET=<sandbox-app-api-secret>
   UPSTOX_ACCESS_TOKEN=
   BROKER_MIRROR_ENABLED=1
   ```
5. Run the OAuth login (same script, just runs against the sandbox app now):
   ```
   python -m src.broker.upstox_login
   ```
6. Restart the backend.

Each new paper trade will fire a market order against the sandbox endpoint.
Inspect outcomes:

```
sqlite3 test.db "SELECT * FROM sandbox_orders ORDER BY id DESC LIMIT 10;"
```

Daily digest emails will include a line: `Sandbox mirror: X sent, Y errors`.
Failed mirrors do **not** affect the local paper-trade ledger.

Out of scope today (will be added later if needed):
- Backfill of existing open paper trades to sandbox
- Auto-retry of failed mirrors
- Cash / position reconciliation
- Mutual fund mirror (Upstox sandbox doesn't support MF orders)
- Bare MCX commodity signals (these are spot signals, not orderable)
````

- [ ] **Step 13.3: Commit**

```
git add .env.example docs/setup-upstox.md
git commit -m "docs(broker): document sandbox mirror setup"
```

---

## Final verification

- [ ] **Run the full test suite**

```
stockEnv\Scripts\python.exe -m pytest tests -q
```

Expected: all green.

- [ ] **Smoke test (with mirror disabled — default)**

Run the backend (`uvicorn src.main:app`) with `BROKER_MIRROR_ENABLED` unset or `=0`. Confirm the brain pipeline behaves identically to before (no `sandbox_orders` rows written, no Upstox calls).

- [ ] **Smoke test (with mirror enabled, on a sandbox app set up by the user)**

Set `BROKER_MIRROR_ENABLED=1`, point `UPSTOX_BASE_URL` at sandbox, populate sandbox `UPSTOX_ACCESS_TOKEN`, restart. Trigger one paper trade (e.g. wait for `instant_emit_job` or call the API), verify a `sandbox_orders` row with `status='sent'` appears, and verify the trade appears in the Upstox sandbox UI.

---

## Self-Review Checklist

- [x] **Spec coverage** — every section of the spec is implemented:
  - Architecture (Tasks 1, 5, 6)
  - Components: paper_broker (5, 6), SandboxOrder (1), upstox_client.place_order (2), instruments resolver (3, 4)
  - Data flow: open via ledger.open_trade (7), via translation_job + proactive_job (9), via commodity_job (10); close via evaluate_exit + close_for_reverse (8) and evaluate_exit_option (11)
  - Error handling: tested in Task 6 (mirror_open error/exception paths) and Task 7 (local trade still commits)
  - Testing: unit + integration tests in Tasks 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12
  - Migration / rollout: Task 13 (.env.example + docs/setup-upstox.md)
  - Visibility: daily digest summary (Task 12), `sandbox_orders` event log (Task 1)

- [x] **No placeholders** — every step has either concrete code or a precise "locate X, add Y" instruction with the exact line to add.

- [x] **Type consistency** — `mirror_open(trade)`, `mirror_close(trade, exit_reason)`, `equity_instrument_key(ticker)`, `option_instrument_key(underlying, strike, expiry, option_type)`, `place_order(instrument_key, quantity, transaction_type, ...)` are used consistently throughout. The `SandboxOrder` field names (trade_id, action, instrument_key, quantity, transaction_type, status, upstox_order_id, error_msg, created_at) are identical across model definition, tests, and the digest aggregation.

- [x] **Bite-sized tasks** — each task has 4-6 steps of 2-5 minutes each. TDD throughout (failing test → implementation → passing test → commit).
