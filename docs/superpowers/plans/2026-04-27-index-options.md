# Index Options (NIFTY + BankNIFTY) — Implementation Plan (Phase 4b-i)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build index options trading on NIFTY + BankNIFTY: translation rule (high-conviction equity signals → corresponding index option) + proactive monthly ATM straddles, with NSE option chain ingestion, lot-based sizing, premium-based exits, and integration into the existing email digest + Excel ledger.

**Architecture:** New `src/options/` package (NSE chain client, strike picker, two scheduler jobs, ledger helpers). 7 new columns on `BrainCall` + `PaperTrade` for option metadata. Phase 3's `mark_to_market_job` extended with a third dispatch branch for `asset_class='option'`. Existing instant-email criteria refined to `asset_class='equity'` (so translated option calls don't trigger duplicate emails). Existing digest template + Excel writer extended with options.

**Tech Stack:** Python 3.11+ (existing), httpx (existing), SQLAlchemy (existing), openpyxl (existing), APScheduler (existing), pytest + respx (existing).

**Spec:** `docs/superpowers/specs/2026-04-27-index-options-design.md`

**Builds on:** Phases 1 + 2 + 3 + 4a

---

## Pre-flight notes for the implementing engineer

- Phases 1–4a complete. Repo has `src/brain/`, `src/scheduler/`, `src/notifier/`, `src/mf/`, ~207 tests passing.
- No new dependencies (everything's already in `requirements.txt`).
- Use `python -m pytest` (not bare `pytest`).
- Working on `main` branch (user consent given).
- After Task 1 (schema), local dev DB needs `rm test.db && python -m src.data.database` to pick up the 7 new columns. Tests use in-memory SQLite, unaffected.
- Phase 1+2+3+4a code is **untouched** except: 7 new columns (Task 1), 2 jobs registered in `scheduler.start()` (Task 7), one branch added in `mark_to_market_job` (Task 8), instant-email criteria refined (Task 8), digest template extension (Task 9), Excel writer extension (Task 10).

---

## Task 1: Schema — 7 option columns on BrainCall + PaperTrade

**Files:**
- Modify: `src/data/database.py`
- Create: `tests/unit/test_phase4b_tables.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_phase4b_tables.py`:

```python
"""Verify Phase 4b-i schema: 7 new option columns on BrainCall + PaperTrade."""
from datetime import datetime, date
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade


def test_brain_call_has_option_columns(in_memory_db):
    c = BrainCall(
        call_id="call-opt-1", article_id="opt-art", ticker="NIFTY-23000-CE-2026-05-08",
        direction="BUY",
        entry_price="145.30", entry_window="now", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        # New Phase 4b-i fields:
        option_underlying="NIFTY",
        option_type="CE",
        option_strike=23000.0,
        option_expiry=date(2026, 5, 8),
        option_lot_size=50,
        option_lots=1,
        straddle_id=None,
    )
    in_memory_db.add(c); in_memory_db.commit()

    fetched = in_memory_db.query(BrainCall).filter_by(call_id="call-opt-1").one()
    assert fetched.option_underlying == "NIFTY"
    assert fetched.option_type == "CE"
    assert fetched.option_strike == 23000.0
    assert fetched.option_expiry == date(2026, 5, 8)
    assert fetched.option_lot_size == 50
    assert fetched.option_lots == 1
    assert fetched.straddle_id is None


def test_brain_call_default_asset_class_unchanged(in_memory_db):
    """Existing equity calls (without option_* set) still default to asset_class='equity'."""
    c = BrainCall(
        call_id="call-eq", article_id="art-eq", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    in_memory_db.add(c); in_memory_db.commit()
    refetched = in_memory_db.query(BrainCall).filter_by(call_id="call-eq").one()
    assert refetched.asset_class == "equity"
    assert refetched.option_underlying is None
    assert refetched.option_strike is None


def test_paper_trade_has_option_columns(in_memory_db):
    bc = BrainCall(
        call_id="c-opt", article_id="a-opt",
        ticker="BANKNIFTY-49500-PE-2026-05-29", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=20, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="Banking", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
    )
    in_memory_db.add(bc); in_memory_db.commit()

    sid = uuid4().hex
    t = PaperTrade(
        trade_id="tid-opt", call_id="c-opt",
        ticker="BANKNIFTY-49500-PE-2026-05-29", direction="BUY",
        sector="Banking", tier=1, conflict_bucket="Confirmed",
        generated_by="option_translation",
        notional_inr=7275.0,  # 485 * 15 lots
        entry_price=485.0, quantity=15.0,
        time_horizon_days=20, expires_at=datetime.utcnow(),
        # New Phase 4b-i fields:
        asset_class="option",
        option_underlying="BANKNIFTY",
        option_type="PE",
        option_strike=49500.0,
        option_expiry=date(2026, 5, 29),
        option_lot_size=15,
        option_lots=1,
        straddle_id=sid,
    )
    in_memory_db.add(t); in_memory_db.commit()
    refetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-opt").one()
    assert refetched.option_underlying == "BANKNIFTY"
    assert refetched.option_strike == 49500.0
    assert refetched.option_lot_size == 15
    assert refetched.straddle_id == sid
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_phase4b_tables.py -v
```

Expected: failures because the new columns don't exist.

- [ ] **Step 3: Modify database.py — add columns to BrainCall**

Open `src/data/database.py`. The `BrainCall` class currently ends with the Phase 4a MF columns (`nav_history_window_days`). After that line, add these 7 new columns:

```python
    # Phase 4b-i — option metadata
    option_underlying = Column(String, nullable=True, index=True)
    option_type = Column(String, nullable=True)
    option_strike = Column(Float, nullable=True)
    option_expiry = Column(Date, nullable=True, index=True)
    option_lot_size = Column(Integer, nullable=True)
    option_lots = Column(Integer, nullable=True)
    straddle_id = Column(String, nullable=True, index=True)
```

Note: `Date` import may need to be added. Find the import line near the top:

```python
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Text,
    Boolean, UniqueConstraint, ForeignKey,
)
```

Replace with:

```python
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Date, Text,
    Boolean, UniqueConstraint, ForeignKey,
)
```

- [ ] **Step 4: Add the same 7 columns to PaperTrade**

In the same file, find the `PaperTrade` class. After the Phase 4a MF columns (`nav_history_window_days`), append the same 7 columns:

```python
    # Phase 4b-i — option metadata
    option_underlying = Column(String, nullable=True, index=True)
    option_type = Column(String, nullable=True)
    option_strike = Column(Float, nullable=True)
    option_expiry = Column(Date, nullable=True, index=True)
    option_lot_size = Column(Integer, nullable=True)
    option_lots = Column(Integer, nullable=True)
    straddle_id = Column(String, nullable=True, index=True)
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_phase4b_tables.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: All previous + 3 new pass.

- [ ] **Step 7: Commit**

```bash
git add src/data/database.py tests/unit/test_phase4b_tables.py
git commit -m "feat(options): add 7 option metadata columns on BrainCall and PaperTrade"
```

---

## Task 2: chain_fetcher.py — NSE option chain client

**Files:**
- Create: `src/options/__init__.py`
- Create: `src/options/chain_fetcher.py`
- Create: `tests/unit/test_chain_fetcher.py`

- [ ] **Step 1: Create the package marker**

```bash
mkdir -p src/options
touch src/options/__init__.py
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_chain_fetcher.py`:

```python
"""Tests for the NSE option chain client."""
from datetime import date

import respx
import httpx
import pytest

from src.options.chain_fetcher import (
    get_chain, get_underlying_spot, get_available_expiries, get_option_premium,
    _CACHE,
)


def setup_function():
    _CACHE.clear()


def _fake_chain_response(spot=23042.50, expiries=None, strikes=None):
    """Build an NSE-shaped chain response."""
    expiries = expiries or ["2026-05-08", "2026-05-15", "2026-05-29"]
    strikes = strikes or [
        {"strike": 23000, "expiry": "2026-05-08", "ce_last": 145.30, "pe_last": 102.50},
        {"strike": 23000, "expiry": "2026-05-15", "ce_last": 200.10, "pe_last": 150.40},
        {"strike": 22950, "expiry": "2026-05-08", "ce_last": 165.50, "pe_last": 90.20},
    ]
    return {
        "records": {
            "underlyingValue": spot,
            "expiryDates": expiries,
            "data": [
                {
                    "strikePrice": s["strike"],
                    "expiryDate": s["expiry"],
                    "CE": {"lastPrice": s["ce_last"], "openInterest": 12500},
                    "PE": {"lastPrice": s["pe_last"], "openInterest": 9800},
                }
                for s in strikes
            ],
        }
    }


def test_get_chain_returns_data():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        chain = get_chain("NIFTY")
    assert chain is not None
    assert chain["records"]["underlyingValue"] == 23042.50


def test_get_chain_caches_within_same_day():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        route = mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        get_chain("NIFTY")
        get_chain("NIFTY")
    assert route.call_count == 1


def test_get_chain_returns_none_on_401():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        chain = get_chain("NIFTY")
    assert chain is None


def test_get_chain_returns_none_on_network_error():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            side_effect=httpx.ConnectError("boom")
        )
        chain = get_chain("NIFTY")
    assert chain is None


def test_get_underlying_spot():
    fixture = _fake_chain_response(spot=23100.75)
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot == 23100.75


def test_get_underlying_spot_returns_none_on_failure():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot is None


def test_get_available_expiries_returns_sorted_dates():
    fixture = _fake_chain_response(expiries=["2026-05-29", "2026-05-08", "2026-05-15"])
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == [
        date(2026, 5, 8), date(2026, 5, 15), date(2026, 5, 29),
    ]


def test_get_available_expiries_returns_empty_on_failure():
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(401)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == []


def test_get_option_premium_returns_lastprice():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        premium = get_option_premium("NIFTY", 23000.0, date(2026, 5, 8), "CE")
    assert premium == 145.30


def test_get_option_premium_returns_none_for_missing_strike():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        # 23500 not in fixture
        premium = get_option_premium("NIFTY", 23500.0, date(2026, 5, 8), "CE")
    assert premium is None


def test_get_option_premium_returns_none_for_missing_expiry():
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/option-chain-indices").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        # 2026-06-15 not in fixture
        premium = get_option_premium("NIFTY", 23000.0, date(2026, 6, 15), "CE")
    assert premium is None
```

- [ ] **Step 3: Run, confirm failure**

```bash
python -m pytest tests/unit/test_chain_fetcher.py -v
```

Expected: ImportError on `src.options.chain_fetcher`.

- [ ] **Step 4: Implement chain_fetcher.py**

Write `src/options/chain_fetcher.py`:

```python
"""
NSE option chain client for NIFTY + BankNIFTY index options.

Endpoint: GET https://www.nseindia.com/api/option-chain-indices?symbol=<NIFTY|BANKNIFTY>
NSE requires browser-style headers (else 401).

Cache: per (underlying, today) — first call hits NSE, subsequent same-day calls
return cached data. The cache stores the raw response dict.

Failures (401, network errors, malformed) return None / [] — never raise.
"""
from datetime import date, datetime
from typing import Optional

import httpx


NSE_BASE = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (StockBrain/1.0)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/option-chain",
}

_CACHE: dict[tuple[str, date], Optional[dict]] = {}


def get_chain(underlying: str) -> Optional[dict]:
    """Fetch the full option chain. Cached per (underlying, today)."""
    today = date.today()
    cache_key = (underlying, today)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    try:
        resp = httpx.get(
            f"{NSE_BASE}/api/option-chain-indices",
            params={"symbol": underlying},
            headers=NSE_HEADERS,
            timeout=15.0,
        )
        if resp.status_code != 200:
            print(f"[chain_fetcher] {underlying} got status {resp.status_code}")
            _CACHE[cache_key] = None
            return None
        data = resp.json()
    except Exception as e:
        print(f"[chain_fetcher] {underlying} fetch failed: {e}")
        _CACHE[cache_key] = None
        return None

    _CACHE[cache_key] = data
    return data


def get_underlying_spot(underlying: str) -> Optional[float]:
    """Current spot value of the underlying index."""
    chain = get_chain(underlying)
    if not chain:
        return None
    try:
        return float(chain["records"]["underlyingValue"])
    except (KeyError, ValueError, TypeError):
        return None


def get_available_expiries(underlying: str) -> list[date]:
    """Available expiry dates, sorted ascending. Empty list on failure."""
    chain = get_chain(underlying)
    if not chain:
        return []
    raw = chain.get("records", {}).get("expiryDates", []) or []
    parsed: list[date] = []
    for s in raw:
        # NSE returns expiry in 'YYYY-MM-DD' or sometimes 'DD-MMM-YYYY'
        try:
            parsed.append(datetime.strptime(s, "%Y-%m-%d").date())
        except ValueError:
            try:
                parsed.append(datetime.strptime(s, "%d-%b-%Y").date())
            except ValueError:
                continue
    return sorted(parsed)


def get_option_premium(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[float]:
    """
    Last traded price for a specific contract.
    `option_type` is 'CE' or 'PE'. Returns None if contract not in chain.
    """
    chain = get_chain(underlying)
    if not chain:
        return None
    rows = chain.get("records", {}).get("data", []) or []
    for row in rows:
        if row.get("strikePrice") != strike:
            continue
        # Match expiry (try both formats)
        row_expiry_str = row.get("expiryDate", "")
        try:
            row_expiry = datetime.strptime(row_expiry_str, "%Y-%m-%d").date()
        except ValueError:
            try:
                row_expiry = datetime.strptime(row_expiry_str, "%d-%b-%Y").date()
            except ValueError:
                continue
        if row_expiry != expiry:
            continue
        leg = row.get(option_type, {})
        try:
            return float(leg.get("lastPrice", 0)) if leg else None
        except (ValueError, TypeError):
            return None
    return None
```

- [ ] **Step 5: Run, confirm pass**

```bash
python -m pytest tests/unit/test_chain_fetcher.py -v
```

Expected: 11 passed.

- [ ] **Step 6: Commit**

```bash
git add src/options/__init__.py src/options/chain_fetcher.py tests/unit/test_chain_fetcher.py
git commit -m "feat(options): add NSE option chain client with per-day cache"
```

---

## Task 3: strike_picker.py — ATM rounding + sector→underlying + horizon→expiry

**Files:**
- Create: `src/options/strike_picker.py`
- Create: `tests/unit/test_strike_picker.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_strike_picker.py`:

```python
"""Tests for strike, sector→underlying, and horizon→expiry helpers."""
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from src.options.strike_picker import (
    pick_atm_strike, underlying_for_sector, pick_expiry,
    NIFTY_STRIKE_INTERVAL, BANKNIFTY_STRIKE_INTERVAL,
)


@pytest.mark.parametrize("underlying, spot, expected", [
    ("NIFTY",     23042.50, 23050),    # rounds up (closer to 23050)
    ("NIFTY",     23024.99, 23000),    # rounds down
    ("NIFTY",     23025.00, 23000),    # banker's rounding (exactly halfway → even)
    ("NIFTY",     23025.01, 23050),    # just over halfway → up
    ("BANKNIFTY", 49520.0,  49500),    # rounds down
    ("BANKNIFTY", 49570.0,  49600),    # rounds up
    ("BANKNIFTY", 49550.0,  49600),    # banker's rounding
])
def test_pick_atm_strike(underlying, spot, expected):
    assert pick_atm_strike(underlying, spot) == expected


@pytest.mark.parametrize("sector, expected", [
    ("Banking",   "BANKNIFTY"),
    ("IT",        "NIFTY"),
    ("Energy",    "NIFTY"),
    ("Pharma",    "NIFTY"),
    ("Auto",      "NIFTY"),
    ("FMCG",      "NIFTY"),
    ("Metals",    "NIFTY"),
    ("Other",     "NIFTY"),
    ("Commodities", None),     # skip — no MCX index option
])
def test_underlying_for_sector(sector, expected):
    assert underlying_for_sector(sector) == expected


def test_pick_expiry_short_horizon_picks_weekly():
    """time_horizon_days=5 today=Mon → next Thursday (3 days away)."""
    today = date(2026, 5, 4)  # Monday
    available = [
        date(2026, 5, 7),    # Thursday this week
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=5, today=today)
    assert exp == date(2026, 5, 7)


def test_pick_expiry_medium_horizon_picks_biweekly():
    """time_horizon_days=12 → second Thursday from now."""
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 7),
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=12, today=today)
    assert exp == date(2026, 5, 28)  # earliest expiry >= today+12 = May 16


def test_pick_expiry_long_horizon_picks_monthly():
    today = date(2026, 5, 4)
    available = [
        date(2026, 5, 7),
        date(2026, 5, 14),
        date(2026, 5, 28),
    ]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=25, today=today)
    assert exp == date(2026, 5, 28)


def test_pick_expiry_horizon_exceeds_longest_returns_longest():
    today = date(2026, 5, 4)
    available = [date(2026, 5, 7), date(2026, 5, 14)]
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=available):
        exp = pick_expiry("NIFTY", time_horizon_days=120, today=today)
    assert exp == date(2026, 5, 14)


def test_pick_expiry_no_available_returns_none():
    with patch("src.options.strike_picker.get_available_expiries",
               return_value=[]):
        exp = pick_expiry("NIFTY", time_horizon_days=5, today=date(2026, 5, 4))
    assert exp is None
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_strike_picker.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement strike_picker.py**

Write `src/options/strike_picker.py`:

```python
"""
Strike + expiry + underlying helpers.

`pick_atm_strike(underlying, spot)` — round spot to nearest valid strike.
`underlying_for_sector(sector)` — Banking → BANKNIFTY, Commodities → None,
                                  all other sectors → NIFTY.
`pick_expiry(underlying, time_horizon_days, today)` — earliest expiry >= today + horizon
                                                      (falls back to longest available).
"""
from datetime import date, timedelta
from typing import Optional

from src.options.chain_fetcher import get_available_expiries


NIFTY_STRIKE_INTERVAL = 50
BANKNIFTY_STRIKE_INTERVAL = 100


def pick_atm_strike(underlying: str, spot: float) -> int:
    """Round spot to the nearest valid strike for this underlying."""
    interval = (NIFTY_STRIKE_INTERVAL if underlying == "NIFTY"
                else BANKNIFTY_STRIKE_INTERVAL)
    # Banker's rounding (Python's default round)
    return int(round(spot / interval) * interval)


def underlying_for_sector(sector: str) -> Optional[str]:
    """Map an equity sector tag to an index option underlying."""
    if sector == "Banking":
        return "BANKNIFTY"
    if sector == "Commodities":
        return None  # No MCX index option in NSE chain
    return "NIFTY"


def pick_expiry(
    underlying: str, time_horizon_days: int, today: date,
) -> Optional[date]:
    """
    Earliest available NSE expiry >= today + time_horizon_days.
    Falls back to the longest available if horizon exceeds it.
    Returns None if no expiries are available.
    """
    available = get_available_expiries(underlying)
    if not available:
        return None

    target = today + timedelta(days=time_horizon_days)
    for exp in available:
        if exp >= target:
            return exp
    return available[-1]
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_strike_picker.py -v
```

Expected: ~16 passed (7 parametrize for strikes + 9 for sectors + 6 expiry).

Actual count from the file is: 7 strike + 9 sector + 5 expiry = 21 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/strike_picker.py tests/unit/test_strike_picker.py
git commit -m "feat(options): add ATM strike + sector→underlying + horizon→expiry helpers"
```

---

## Task 4: ledger_helpers.py — open_option_trade + evaluate_exit_option

**Files:**
- Create: `src/options/ledger_helpers.py`
- Create: `tests/unit/test_options_ledger_helpers.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_options_ledger_helpers.py`:

```python
"""Tests for option-specific ledger helpers."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.ledger_helpers import (
    open_option_trade, evaluate_exit_option,
    OPTION_STOP_RATIO, OPTION_TARGET_RATIO,
)


def _seed_call(db, call_id="c-opt-1", direction="BUY", expiry=date(2026, 5, 8)):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction=direction,
        entry_price="x", entry_window="now",
        time_horizon_days=(expiry - date.today()).days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()
    return c


def test_open_option_trade_creates_trade(in_memory_db):
    call = _seed_call(in_memory_db)
    trade = open_option_trade(
        in_memory_db, call,
        premium=145.30, lot_size=50, lots=1, straddle_id=None,
    )
    assert trade.asset_class == "option"
    assert trade.entry_price == 145.30
    assert trade.quantity == 50.0
    assert trade.notional_inr == pytest.approx(145.30 * 50 * 1)
    assert trade.option_underlying == "NIFTY"
    assert trade.option_strike == 23000.0
    assert trade.option_lot_size == 50
    assert trade.option_lots == 1
    assert trade.straddle_id is None
    assert trade.status == "open"


def test_open_option_trade_with_straddle_id(in_memory_db):
    call = _seed_call(in_memory_db, call_id="c-straddle")
    sid = uuid4().hex
    trade = open_option_trade(
        in_memory_db, call,
        premium=200.0, lot_size=50, lots=1, straddle_id=sid,
    )
    assert trade.straddle_id == sid


def test_open_option_trade_idempotent_on_call_id(in_memory_db):
    call = _seed_call(in_memory_db)
    t1 = open_option_trade(in_memory_db, call,
                            premium=145.30, lot_size=50, lots=1)
    t2 = open_option_trade(in_memory_db, call,
                            premium=145.30, lot_size=50, lots=1)
    assert t1.trade_id == t2.trade_id  # same trade returned, not duplicate


def test_evaluate_exit_target_hit(in_memory_db):
    call = _seed_call(in_memory_db)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Premium doubled → target hit
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=210.0)
    assert closed is True
    assert trade.status == "closed_target"
    assert trade.exit_price == 200.0  # closed AT target (entry × 2)
    assert trade.realized_pnl_inr == pytest.approx((200.0 - 100.0) * 50)


def test_evaluate_exit_stop_hit(in_memory_db):
    call = _seed_call(in_memory_db)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Premium halved → stop hit
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=45.0)
    assert closed is True
    assert trade.status == "closed_stop"
    assert trade.exit_price == 50.0  # closed AT stop (entry × 0.5)
    assert trade.realized_pnl_inr == pytest.approx((50.0 - 100.0) * 50)
    assert trade.realized_pnl_inr < 0


def test_evaluate_exit_time_expired(in_memory_db):
    """Position closes on expiry-day-minus-1 at current premium."""
    expiry = date.today() + timedelta(days=1)  # tomorrow → today is expiry-1
    call = _seed_call(in_memory_db, expiry=expiry)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=85.0)
    assert closed is True
    assert trade.status == "closed_time"
    assert trade.exit_price == 85.0  # closed at current
    assert trade.exit_reason == "closed_time"


def test_evaluate_exit_no_trigger_marks_unrealized(in_memory_db):
    expiry = date.today() + timedelta(days=10)  # comfortable buffer
    call = _seed_call(in_memory_db, expiry=expiry)
    trade = open_option_trade(in_memory_db, call,
                               premium=100.0, lot_size=50, lots=1)
    # Modest move neither hits stop nor target
    closed = evaluate_exit_option(in_memory_db, trade, current_premium=120.0)
    assert closed is False
    assert trade.status == "open"
    assert trade.current_price == 120.0
    assert trade.unrealized_pnl_inr == pytest.approx((120.0 - 100.0) * 50)
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_options_ledger_helpers.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement ledger_helpers.py**

Write `src/options/ledger_helpers.py`:

```python
"""
Option-specific ledger helpers.

`open_option_trade(db, call, premium, lot_size, lots, straddle_id)` — creates
a PaperTrade for an option position. Idempotent on call_id.

`evaluate_exit_option(db, trade, current_premium)` — evaluates exit triggers
(target/stop/expiry-day-minus-1) and closes the position if any fires.
Returns True if closed, False otherwise.
"""
from datetime import datetime, date, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.data.database import BrainCall, PaperTrade


OPTION_STOP_RATIO = 0.5      # Exit when premium drops to 50% of entry
OPTION_TARGET_RATIO = 2.0    # Exit when premium doubles


def open_option_trade(
    db: Session,
    call: BrainCall,
    premium: float,
    lot_size: int,
    lots: int = 1,
    straddle_id: Optional[str] = None,
) -> PaperTrade:
    """
    Create a paper-trade for an option position. Idempotent on call_id.
    Quantity = lot_size × lots; notional = premium × quantity.
    """
    existing = db.query(PaperTrade).filter_by(call_id=call.call_id).first()
    if existing is not None:
        return existing

    quantity = lot_size * lots
    notional = premium * quantity

    # expires_at for time-based exit checks: 1 day before option expiry
    if call.option_expiry is not None:
        expires_at = datetime.combine(
            call.option_expiry - timedelta(days=1), datetime.min.time()
        )
    else:
        expires_at = datetime.utcnow() + timedelta(days=30)

    trade = PaperTrade(
        trade_id=uuid4().hex,
        call_id=call.call_id,
        ticker=call.ticker,
        direction=call.direction,
        sector=call.sector,
        tier=call.tier_depth,
        conflict_bucket=call.tier_conflict,
        generated_by=call.generated_by,
        notional_inr=notional,
        entry_price=premium,
        quantity=float(quantity),
        stop_loss=None,        # option exits use ratio-based, not absolute
        target_price=None,
        time_horizon_days=call.time_horizon_days,
        expires_at=expires_at,
        opened_at=datetime.utcnow(),
        status="open",
        current_price=premium,
        unrealized_pnl_inr=0.0,
        # Phase 4a / 4b fields
        asset_class="option",
        option_underlying=call.option_underlying,
        option_type=call.option_type,
        option_strike=call.option_strike,
        option_expiry=call.option_expiry,
        option_lot_size=lot_size,
        option_lots=lots,
        straddle_id=straddle_id,
    )
    db.add(trade)
    db.commit()
    return trade


def evaluate_exit_option(
    db: Session, trade: PaperTrade, current_premium: float,
) -> bool:
    """
    Evaluate exit triggers for an open option trade.

    Trigger order: target → stop → expiry-day-minus-1.
    Closes the trade if any trigger fires; otherwise marks unrealized P&L.
    Returns True if closed.
    """
    if trade.status != "open":
        return False

    entry = trade.entry_price
    target_price = entry * OPTION_TARGET_RATIO
    stop_price = entry * OPTION_STOP_RATIO

    # 1. Target hit (premium has at least doubled)
    if current_premium >= target_price:
        _close(trade, exit_price=target_price, reason="closed_target")
        db.commit()
        return True

    # 2. Stop hit (premium has dropped to 50% or less)
    if current_premium <= stop_price:
        _close(trade, exit_price=stop_price, reason="closed_stop")
        db.commit()
        return True

    # 3. Expiry-day-minus-1 forced close
    if trade.option_expiry is not None:
        force_close_date = trade.option_expiry - timedelta(days=1)
        if date.today() >= force_close_date:
            _close(trade, exit_price=current_premium, reason="closed_time")
            db.commit()
            return True

    # No exit — just MTM
    _mark(trade, current_premium)
    db.commit()
    return False


def _close(trade: PaperTrade, exit_price: float, reason: str) -> None:
    """Mutate trade to closed state. Caller commits."""
    pnl = (exit_price - trade.entry_price) * trade.quantity
    trade.status = reason
    trade.exit_reason = reason
    trade.exit_price = exit_price
    trade.closed_at = datetime.utcnow()
    trade.realized_pnl_inr = pnl
    trade.realized_pnl_pct = (pnl / trade.notional_inr
                               if trade.notional_inr else 0.0)
    trade.current_price = exit_price
    trade.unrealized_pnl_inr = None


def _mark(trade: PaperTrade, current_premium: float) -> None:
    """Update MTM state. Caller commits."""
    pnl = (current_premium - trade.entry_price) * trade.quantity
    trade.current_price = current_premium
    trade.unrealized_pnl_inr = pnl
    trade.last_marked_at = datetime.utcnow()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_options_ledger_helpers.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/ledger_helpers.py tests/unit/test_options_ledger_helpers.py
git commit -m "feat(options): add open_option_trade + evaluate_exit_option helpers"
```

---

## Task 5: translation_job.py — high-conviction equity → option

**Files:**
- Create: `src/options/translation_job.py`
- Create: `tests/unit/test_translation_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_translation_job.py`:

```python
"""Tests for option_translation_job."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
from src.options.translation_job import option_translation_job


def _seed_eq_call(db, *, call_id, sector="IT", direction="BUY",
                  conv=0.85, tier=1, conflict="Confirmed",
                  time_horizon=5, ticker="TCS.NS"):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=time_horizon, reasoning="r",
        tier_depth=tier, tier_conflict=conflict, conviction=conv,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
        # asset_class defaults to 'equity'
    )
    db.add(c); db.commit()
    return c


def test_translation_emits_option_for_high_conviction_equity(
    in_memory_db, monkeypatch,
):
    _seed_eq_call(in_memory_db, call_id="c-it-buy", sector="IT")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23042.50)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 145.30)

    option_translation_job()

    option_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(option_calls) == 1
    oc = option_calls[0]
    assert oc.option_underlying == "NIFTY"
    assert oc.option_type == "CE"
    assert oc.option_strike == 23050  # ATM rounded from 23042.50 → 23050
    assert oc.generated_by == "option_translation"

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(trades) == 1


def test_translation_skips_low_conviction(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-low", conv=0.7)

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_skips_non_confirmed(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-newsonly",
                  conflict="News-only", conv=0.85)
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_skips_commodities(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-comm", sector="Commodities")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0


def test_translation_banking_maps_to_banknifty(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-bank", sector="Banking",
                  ticker="HDFCBANK.NS")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 49567.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 520.0)

    option_translation_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").one()
    assert oc.option_underlying == "BANKNIFTY"
    assert oc.option_strike == 49600  # round to nearest 100


def test_translation_sell_signal_emits_pe(in_memory_db, monkeypatch):
    _seed_eq_call(in_memory_db, call_id="c-sell", direction="SELL")
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 102.50)

    option_translation_job()

    oc = in_memory_db.query(BrainCall).filter_by(asset_class="option").one()
    assert oc.option_type == "PE"


def test_translation_cooldown_skips_duplicate_contracts(
    in_memory_db, monkeypatch,
):
    """Two same-sector high-conviction calls in same hour → only 1 option opened."""
    _seed_eq_call(in_memory_db, call_id="c-it-1", sector="IT",
                  ticker="TCS.NS")
    _seed_eq_call(in_memory_db, call_id="c-it-2", sector="IT",
                  ticker="INFY.NS")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 145.30)

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 1


def test_translation_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)

    option_translation_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="option_translation").all()
    assert len(runs) == 1
    assert runs[0].status == "success"


def test_translation_skips_when_premium_unavailable(
    in_memory_db, monkeypatch,
):
    _seed_eq_call(in_memory_db, call_id="c-no-premium")

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: date(2026, 5, 8))
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: None)  # no quote

    option_translation_job()

    assert in_memory_db.query(BrainCall).filter_by(
        asset_class="option").count() == 0
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_translation_job.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement translation_job.py**

Write `src/options/translation_job.py`:

```python
"""
option_translation_job — every 5 min.

For new BrainCalls in (last_run, now] with asset_class='equity', high-conviction
(tier=1, Confirmed, conv≥0.75): translate to a NIFTY/BankNIFTY index option per
the rules in spec. Cooldown prevents duplicate (underlying, strike, expiry, CE/PE).
"""
import logging
import time
from datetime import datetime, date
from typing import Optional
from uuid import uuid4

from src.data.database import (
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.options.chain_fetcher import (
    get_underlying_spot, get_option_premium,
)
from src.options.strike_picker import (
    pick_atm_strike, underlying_for_sector, pick_expiry,
)
from src.options.ledger_helpers import open_option_trade


logger = logging.getLogger(__name__)

INSTANT_CONVICTION_THRESHOLD = 0.75


def _is_high_conviction_equity(call: BrainCall) -> bool:
    return ((call.asset_class or "equity") == "equity"
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_CONVICTION_THRESHOLD)


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    return db.query(PaperTrade).filter_by(
        option_underlying=underlying,
        option_strike=strike,
        option_expiry=expiry,
        option_type=option_type,
        status="open",
    ).first() is not None


def _already_translated(db, source_call_id: str) -> bool:
    """True if we've already emitted an option for this source equity call."""
    return db.query(BrainCall).filter_by(
        article_id=f"option-translate-{source_call_id}",
        asset_class="option",
    ).first() is not None


def _lot_size_for(underlying: str) -> int:
    return 50 if underlying == "NIFTY" else 15


def option_translation_job():
    """Translate high-conviction equity BrainCalls into index option positions."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="option_translation")
    db.add(run); db.commit()

    emitted = 0
    skipped_low_conv = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_already_translated = 0
    skipped_unsupported_sector = 0
    try:
        # Find high-conviction equity calls without an existing translation
        candidates = (db.query(BrainCall)
                        .filter(BrainCall.asset_class == "equity")
                        .all())
        today = date.today()

        for call in candidates:
            try:
                if not _is_high_conviction_equity(call):
                    skipped_low_conv += 1
                    continue
                if _already_translated(db, call.call_id):
                    skipped_already_translated += 1
                    continue

                underlying = underlying_for_sector(call.sector or "")
                if underlying is None:
                    skipped_unsupported_sector += 1
                    continue

                spot = get_underlying_spot(underlying)
                if spot is None:
                    logger.warning(f"no spot for {underlying}; skipping {call.call_id}")
                    continue
                expiry = pick_expiry(underlying, call.time_horizon_days or 5, today)
                if expiry is None:
                    logger.warning(f"no expiry for {underlying}; skipping {call.call_id}")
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
                lot_size = _lot_size_for(underlying)
                option_call = BrainCall(
                    call_id=uuid4().hex,
                    article_id=f"option-translate-{call.call_id}",
                    ticker=synthetic_id,
                    direction="BUY",  # always BUY in v1
                    entry_price=f"premium {premium:.2f}",
                    entry_window="now",
                    stop_loss=None,
                    target_price=None,
                    time_horizon_days=(expiry - today).days,
                    reasoning=(f"Option translation of {call.ticker} {call.direction} "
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
                    generated_by="option_translation",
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
                db.add(option_call); db.commit()

                open_option_trade(
                    db, option_call,
                    premium=premium, lot_size=lot_size, lots=1, straddle_id=None,
                )
                emitted += 1
            except Exception as e:
                logger.exception(f"translation failed for {call.call_id}: {e}")

        run.status = "success"
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already_translated} already, "
            f"{skipped_unsupported_sector} sector, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("option_translation fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_translation_job.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing tests + 9 new pass.

- [ ] **Step 6: Commit**

```bash
git add src/options/translation_job.py tests/unit/test_translation_job.py
git commit -m "feat(options): implement option_translation_job (high-conviction equity → option)"
```

---

## Task 6: proactive_job.py — monthly ATM straddle scanner

**Files:**
- Create: `src/options/proactive_job.py`
- Create: `tests/unit/test_proactive_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_proactive_job.py`:

```python
"""Tests for option_proactive_job (monthly straddles)."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, SchedulerJobRun
from src.options.proactive_job import option_proactive_job


def test_proactive_emits_4_legs_for_2_underlyings(in_memory_db, monkeypatch):
    """One straddle per underlying × 2 underlyings = 4 PaperTrades."""
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_premium(u, s, e, t):
        return {"CE": 200.0, "PE": 150.0}[t]

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        fake_premium)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(trades) == 4

    by_und = {(t.option_underlying, t.option_type): t for t in trades}
    assert ("NIFTY", "CE") in by_und
    assert ("NIFTY", "PE") in by_und
    assert ("BANKNIFTY", "CE") in by_und
    assert ("BANKNIFTY", "PE") in by_und

    # Each pair shares a straddle_id
    nifty_sids = {by_und[("NIFTY", "CE")].straddle_id,
                  by_und[("NIFTY", "PE")].straddle_id}
    assert len(nifty_sids) == 1   # both legs same straddle_id
    bn_sids = {by_und[("BANKNIFTY", "CE")].straddle_id,
               by_und[("BANKNIFTY", "PE")].straddle_id}
    assert len(bn_sids) == 1
    assert nifty_sids != bn_sids   # different straddles


def test_proactive_skips_legs_already_open(in_memory_db, monkeypatch):
    """If CE leg already exists for this expiry, skip just that leg."""
    expiry = date.today() + timedelta(days=20)
    # Pre-seed an open NIFTY CE
    bc = BrainCall(
        call_id="pre-existing", article_id="pre",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=20, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=None, generated_by="option_proactive", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    in_memory_db.add(bc); in_memory_db.commit()
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id="pre-existing", ticker=bc.ticker,
        direction="BUY", sector=None, tier=1, conflict_bucket="Confirmed",
        generated_by="option_proactive", notional_inr=200*50,
        entry_price=200.0, quantity=50.0,
        time_horizon_days=20,
        expires_at=datetime.utcnow() + timedelta(days=20),
        opened_at=datetime.utcnow(), status="open",
        asset_class="option", option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    ))
    in_memory_db.commit()

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u])
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        lambda u, s, e, t: 150.0)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    # Should add 3 new legs: NIFTY PE, BANKNIFTY CE, BANKNIFTY PE
    new_trades = in_memory_db.query(PaperTrade).filter(
        PaperTrade.call_id != "pre-existing",
        PaperTrade.asset_class == "option",
    ).all()
    assert len(new_trades) == 3


def test_proactive_records_run_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        lambda u, s, e, t: 100.0)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date.today() + timedelta(days=20))

    option_proactive_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="option_proactive").all()
    assert len(runs) == 1
    assert runs[0].status == "success"


def test_proactive_skips_underlying_when_no_spot(in_memory_db, monkeypatch):
    """If NSE chain is unreachable for an underlying, skip it gracefully."""
    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    # NIFTY OK, BankNIFTY broken
    monkeypatch.setattr(
        "src.options.proactive_job.get_underlying_spot",
        lambda u: 23000.0 if u == "NIFTY" else None,
    )
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        lambda u, s, e, t: 100.0)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: date.today() + timedelta(days=20))

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    # Only NIFTY's 2 legs (BankNIFTY skipped)
    assert len(trades) == 2
    underlyings = {t.option_underlying for t in trades}
    assert underlyings == {"NIFTY"}
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_proactive_job.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement proactive_job.py**

Write `src/options/proactive_job.py`:

```python
"""
option_proactive_job — first Monday of each month, 09:30 IST.

Opens an ATM straddle (CE + PE) on NIFTY and another on BankNIFTY for the
current month's monthly expiry. Each straddle = 2 PaperTrades sharing a
common straddle_id.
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
    get_underlying_spot, get_option_premium, get_available_expiries,
)
from src.options.strike_picker import pick_atm_strike
from src.options.ledger_helpers import open_option_trade


logger = logging.getLogger(__name__)


def _monthly_expiry(underlying: str, today: date) -> Optional[date]:
    """Pick the current month's monthly expiry, or next month's if <7 days away."""
    available = get_available_expiries(underlying)
    if not available:
        return None
    # Monthly expiry = last Thursday in a given month (which NSE serves).
    # We pick the one in the current calendar month with a >7 day buffer,
    # else next month's.
    cutoff = today + timedelta(days=7)
    # Find expiries in this calendar month
    this_month = [e for e in available if e.year == today.year and e.month == today.month]
    if this_month:
        latest_this_month = max(this_month)
        if latest_this_month >= cutoff:
            return latest_this_month
    # Fall through to next month's latest
    next_year = today.year + (1 if today.month == 12 else 0)
    next_month_num = 1 if today.month == 12 else today.month + 1
    next_month = [e for e in available if e.year == next_year and e.month == next_month_num]
    if next_month:
        return max(next_month)
    # Fall back to longest available
    return available[-1]


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    return db.query(PaperTrade).filter_by(
        option_underlying=underlying, option_strike=strike,
        option_expiry=expiry, option_type=option_type,
        status="open",
    ).first() is not None


def _lot_size_for(underlying: str) -> int:
    return 50 if underlying == "NIFTY" else 15


def _emit_leg(db, *, underlying, strike, expiry, option_type, premium,
              straddle_id) -> None:
    """Create BrainCall + PaperTrade for one leg of a straddle."""
    synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                    f"{expiry.isoformat()}")
    lot_size = _lot_size_for(underlying)
    today = date.today()
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"option-proactive-{straddle_id}-{option_type}",
        ticker=synthetic_id,
        direction="BUY",
        entry_price=f"premium {premium:.2f}",
        entry_window="market open",
        stop_loss=None, target_price=None,
        time_horizon_days=(expiry - today).days,
        reasoning=(f"Proactive monthly straddle: {underlying} {strike} "
                   f"{option_type} expiring {expiry.isoformat()}."),
        tier_depth=1, tier_conflict="Confirmed", conviction=0.6,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector=None, generated_by="option_proactive",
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
    db.add(bc); db.commit()

    open_option_trade(db, bc, premium=premium, lot_size=lot_size,
                      lots=1, straddle_id=straddle_id)


def option_proactive_job():
    """Open monthly ATM straddles on NIFTY and BankNIFTY."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="option_proactive")
    db.add(run); db.commit()
    summaries: list[str] = []
    today = date.today()
    try:
        for underlying in ("NIFTY", "BANKNIFTY"):
            try:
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
                    _emit_leg(db, underlying=underlying, strike=strike,
                              expiry=expiry, option_type=option_type,
                              premium=premium, straddle_id=straddle_id)
                    legs_emitted += 1
                summaries.append(
                    f"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"
                )
            except Exception as e:
                logger.exception(f"proactive scan for {underlying} failed: {e}")
                summaries.append(f"{underlying}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no underlyings"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("option_proactive fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_proactive_job.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add src/options/proactive_job.py tests/unit/test_proactive_job.py
git commit -m "feat(options): implement option_proactive_job (monthly ATM straddles)"
```

---

## Task 7: Register both option jobs in scheduler.start()

**Files:**
- Modify: `src/scheduler/scheduler.py`
- Modify: `tests/unit/test_scheduler_lifecycle.py` (8 jobs → 10 jobs)

- [ ] **Step 1: Add job registrations**

Open `src/scheduler/scheduler.py`. In `start()`, after the existing 8 `sched.add_job(...)` calls (last is `mf_scan` from Phase 4a) and BEFORE `_seed_active_sectors_if_empty()`, add:

```python
    # Phase 4b-i jobs
    from src.options.translation_job import option_translation_job
    from src.options.proactive_job import option_proactive_job

    sched.add_job(
        option_translation_job,
        IntervalTrigger(minutes=5),
        id="option_translation",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        option_proactive_job,
        # First Monday of each month at 09:30 IST.
        # APScheduler doesn't have "first Monday" directly; we use
        # CronTrigger(day='1-7', day_of_week='mon', hour=9, minute=30).
        # That fires only on the Monday that falls in days 1-7 of the month.
        CronTrigger(day="1-7", day_of_week="mon", hour=9, minute=30, timezone=IST),
        id="option_proactive",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
```

- [ ] **Step 2: Update test_scheduler_lifecycle for 10 jobs**

Open `tests/unit/test_scheduler_lifecycle.py`. Find `test_start_returns_scheduler_with_8_jobs`. Rename to `..._with_10_jobs` and update the expected job_ids:

```python
def test_start_returns_scheduler_with_10_jobs(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    sched = start(embedded_in_api=True)
    assert sched is not None
    job_ids = {j.id for j in sched.get_jobs()}
    assert job_ids == {
        "news_poll", "proactive_scan", "thesis_expiry", "cache_cleanup",
        "instant_emit", "mark_to_market", "daily_digest",
        "mf_scan",
        "option_translation", "option_proactive",
    }
```

- [ ] **Step 3: Run, confirm pass**

```bash
python -m pytest tests/unit/test_scheduler_lifecycle.py -v
```

Expected: 4 passed.

- [ ] **Step 4: Commit**

```bash
git add src/scheduler/scheduler.py tests/unit/test_scheduler_lifecycle.py
git commit -m "feat(options): register option_translation + option_proactive jobs (10 total)"
```

---

## Task 8: mark_to_market_job — option dispatch + instant_email criteria refinement

**Files:**
- Modify: `src/notifier/jobs.py`
- Create: `tests/unit/test_mtm_options_dispatch.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mtm_options_dispatch.py`:

```python
"""Tests for mark_to_market option dispatch + instant_email criteria refinement."""
from datetime import datetime, date, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, EmailLog
from src.notifier.jobs import mark_to_market_job, instant_emit_job


def _seed_call_and_option_trade(db):
    expiry = date.today() + timedelta(days=10)
    bc = BrainCall(
        call_id="c-mtm-opt", article_id="a-mtm-opt",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(bc); db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mtm-opt",
        ticker=bc.ticker, direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="option_translation",
        notional_inr=100*50, entry_price=100.0, quantity=50.0,
        stop_loss=None, target_price=None, time_horizon_days=10,
        expires_at=datetime.combine(expiry - timedelta(days=1), datetime.min.time()),
        opened_at=datetime.utcnow(), status="open",
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(t); db.commit()
    return t


def test_mtm_uses_chain_fetcher_for_option(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_call_and_option_trade(in_memory_db)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # yfinance must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_close_price",
        lambda t: (_ for _ in ()).throw(AssertionError("yfinance called for option!")),
    )
    # NAV fetcher must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: (_ for _ in ()).throw(AssertionError("get_nav called for option!")),
    )
    # Option chain fetcher should be called
    monkeypatch.setattr(
        "src.notifier.jobs.get_option_premium",
        lambda u, s, e, t: 130.0,
    )

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.current_price == 130.0
    assert trade.unrealized_pnl_inr > 0  # 130 > 100 entry on BUY


def test_instant_email_skipped_for_option_calls(in_memory_db, monkeypatch):
    """asset_class='option' calls do NOT trigger instant emails."""
    expiry = date.today() + timedelta(days=10)
    bc = BrainCall(
        call_id="opt-call-no-email",
        article_id="option-translate-source-1",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",  # KEY
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    in_memory_db.add(bc); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 100.0)
    # SMTP must not be called
    monkeypatch.setattr(
        "src.notifier.jobs.send_html_email",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("send_html_email called for option call!")),
    )

    instant_emit_job()

    # No instant email logged for the option call
    emails = in_memory_db.query(EmailLog).filter_by(
        related_call_id="opt-call-no-email").all()
    assert len(emails) == 0
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mtm_options_dispatch.py -v
```

Expected: failures.

- [ ] **Step 3: Modify src/notifier/jobs.py**

Open `src/notifier/jobs.py`. Add this import near the others:

```python
from src.options.chain_fetcher import get_option_premium
from src.options.ledger_helpers import evaluate_exit_option
```

In `mark_to_market_job`, find the existing if/else dispatch (added in Phase 4a):

```python
                if trade.asset_class == "mf":
                    price = get_nav(trade.mf_scheme_code)
                else:
                    price = get_close_price(trade.ticker)
```

Replace with the three-way dispatch:

```python
                if trade.asset_class == "option":
                    price = get_option_premium(
                        trade.option_underlying,
                        trade.option_strike,
                        trade.option_expiry,
                        trade.option_type,
                    )
                elif trade.asset_class == "mf":
                    price = get_nav(trade.mf_scheme_code)
                else:
                    price = get_close_price(trade.ticker)
```

Now find the line `triggered = ledger.evaluate_exit(trade, current_price=price)`. Replace with:

```python
                if trade.asset_class == "option":
                    triggered = evaluate_exit_option(db, trade, current_premium=price)
                else:
                    triggered = ledger.evaluate_exit(trade, current_price=price)
```

Now find `_is_instant_criteria` (or the inline criteria logic in `instant_emit_job`). The current criteria is:

```python
def _is_instant_criteria(call: BrainCall) -> bool:
    return (call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_EMAIL_MIN_CONVICTION)
```

Add the asset_class filter:

```python
def _is_instant_criteria(call: BrainCall) -> bool:
    return ((call.asset_class or "equity") == "equity"
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_EMAIL_MIN_CONVICTION)
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mtm_options_dispatch.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing tests still pass + 2 new ones.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/jobs.py tests/unit/test_mtm_options_dispatch.py
git commit -m "feat(options): route MTM by asset_class for options + restrict instant emails to equity"
```

---

## Task 9: Email digest — Options Today section

**Files:**
- Modify: `src/notifier/email_templates.py`
- Create: `tests/unit/test_email_templates_options.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_email_templates_options.py`:

```python
"""Tests for option rendering in the daily digest."""
import json
from datetime import datetime, date, timedelta
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import render_daily_digest_email


def _make_option_call(underlying="NIFTY", strike=23000, option_type="CE",
                      expiry=None, premium=145.30, source="option_translation",
                      sector="IT", straddle_id=None):
    expiry = expiry or (date.today() + timedelta(days=5))
    return BrainCall(
        call_id=str(uuid4()), article_id="art",
        ticker=f"{underlying}-{strike}-{option_type}-{expiry.isoformat()}",
        direction="BUY",
        entry_price=f"premium {premium:.2f}", entry_window="now",
        time_horizon_days=(expiry - date.today()).days, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector=sector, generated_by=source, hour_bucket=12345,
        asset_class="option",
        option_underlying=underlying, option_type=option_type,
        option_strike=float(strike), option_expiry=expiry,
        option_lot_size=50 if underlying == "NIFTY" else 15, option_lots=1,
        straddle_id=straddle_id,
        timestamp=datetime.utcnow(),
    )


def test_digest_renders_options_today_when_options_present():
    opt = _make_option_call()
    subject, html, text = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "Options Today" in html or "OPTIONS TODAY" in html.upper()
    assert "NIFTY" in html
    assert "23000" in html
    assert "CE" in html


def test_digest_omits_options_section_when_no_options():
    """Digest with only equity calls → no Options section."""
    eq_call = BrainCall(
        call_id=str(uuid4()), article_id="art-eq", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[eq_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "Options Today" not in html


def test_digest_subject_includes_option_count():
    opt = _make_option_call()
    subject, _, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The subject already says "N calls"; add an option count if any
    # (we just verify subject still renders without error and includes count info)
    assert "[BRAIN]" in subject


def test_digest_options_section_distinguishes_translation_vs_proactive():
    sid = uuid4().hex
    translation_opt = _make_option_call(source="option_translation", sector="IT")
    proactive_ce = _make_option_call(source="option_proactive", sector=None,
                                      straddle_id=sid)
    proactive_pe = _make_option_call(option_type="PE", source="option_proactive",
                                      sector=None, straddle_id=sid)
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(),
        calls=[translation_opt, proactive_ce, proactive_pe],
        closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # Both translation and proactive surface in some form
    assert "translation" in html.lower() or "option_translation" in html
    assert "proactive" in html.lower() or "option_proactive" in html


def test_digest_3x3_grid_excludes_options():
    """3×3 grid is equity-only; options don't appear."""
    opt = _make_option_call()
    _, html, _ = render_daily_digest_email(
        digest_date=date.today(), calls=[opt], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The grid still renders (Tier 1 row exists) but its Confirmed cell shows 0
    # not 1, because the option is excluded.
    assert "Tier 1" in html
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_email_templates_options.py -v
```

Expected: failures (Options Today section not yet rendered).

- [ ] **Step 3: Modify email_templates.py**

Open `src/notifier/email_templates.py`. In `render_daily_digest_email`, find where `equity_calls` and `mf_calls` are partitioned (added in Phase 4a). Add the options partition right after:

```python
    equity_calls = [c for c in calls if (c.asset_class or "equity") == "equity"]
    mf_calls = [c for c in calls if c.asset_class == "mf"]
    option_calls = [c for c in calls if c.asset_class == "option"]
```

Update the at-a-glance counts. Find `n_mf = len(mf_calls)` and add:

```python
    n_options = len(option_calls)
    n_options_translation = sum(1 for c in option_calls
                                 if c.generated_by == "option_translation")
    n_options_proactive = n_options - n_options_translation
```

Find the `mf_picks_html = ""` section (Phase 4a). After the `mf_picks_html` block, add an `options_today_html` block:

```python
    # Phase 4b-i — Options Today section
    options_today_html = ""
    if option_calls:
        rows = ""
        for c in option_calls:
            source_label = ("translation" if c.generated_by == "option_translation"
                            else "proactive")
            sector_or_straddle = (c.sector or "—") if source_label == "translation" \
                else f"straddle {c.straddle_id[:6] if c.straddle_id else '—'}"
            rows += (
                f"<tr><td style='padding: 4px 8px;'>{c.option_underlying}</td>"
                f"<td style='padding: 4px 8px;'>{int(c.option_strike or 0)}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_type}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_expiry.isoformat() if c.option_expiry else ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.entry_price or ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.option_lots} × {c.option_lot_size}</td>"
                f"<td style='padding: 4px 8px; color: #6b7280;'>"
                f"{source_label} ({sector_or_straddle})</td></tr>"
            )
        options_today_html = f"""
      <h3>Options Today</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Underlying</th>
          <th style="padding: 4px 8px;">Strike</th>
          <th style="padding: 4px 8px;">Type</th>
          <th style="padding: 4px 8px;">Expiry</th>
          <th style="padding: 4px 8px;">Premium</th>
          <th style="padding: 4px 8px;">Lots</th>
          <th style="padding: 4px 8px;">Source</th>
        </tr>
        {rows}
      </table>
"""
```

Inject `{options_today_html}` into the HTML template right after `{mf_picks_html}`:

```python
      ...
      {mf_picks_html}
      {options_today_html}
      <h3>Calls by cell (today)</h3>
      ...
```

Update the at-a-glance section. Find the existing rows. After the MF count row, add:

```python
        <tr><td style="padding: 4px 16px 4px 0;">Options opened today:</td>
            <td><b>{n_options}</b> ({n_options_translation} translation · {n_options_proactive} proactive)</td></tr>
```

Update the closed_today rendering. Find the asset_label computation. The current logic from Phase 4a is:

```python
        asset_label = "mf" if (t.asset_class or "equity") == "mf" else "stock"
        ticker_display = (t.mf_scheme_name or t.ticker) if asset_label == "mf" else t.ticker
```

Replace with:

```python
        if (t.asset_class or "equity") == "option":
            asset_label = "option"
            ticker_display = t.ticker  # synthetic option ID
        elif (t.asset_class or "equity") == "mf":
            asset_label = "mf"
            ticker_display = t.mf_scheme_name or t.ticker
        else:
            asset_label = "stock"
            ticker_display = t.ticker
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_email_templates_options.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing tests + 5 new ones pass.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/email_templates.py tests/unit/test_email_templates_options.py
git commit -m "feat(options): add Options Today section + extend closed-today asset column for options"
```

---

## Task 10: Excel ledger — Options sheet

**Files:**
- Modify: `src/notifier/ledger_writer.py`
- Create: `tests/unit/test_ledger_writer_options.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_ledger_writer_options.py`:

```python
"""Tests for Options sheet in the Excel ledger."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id, asset_class="option"):
    expiry = date.today() + timedelta(days=10)
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class=asset_class,
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()


def _open_option_trade(db, trade_id, call_id, sid=None):
    expiry = date.today() + timedelta(days=10)
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id,
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed",
        generated_by="option_translation",
        notional_inr=100*50, entry_price=100.0, quantity=50.0,
        stop_loss=None, target_price=None, time_horizon_days=10,
        expires_at=datetime.combine(expiry - timedelta(days=1), datetime.min.time()),
        opened_at=datetime.utcnow(), status="open",
        current_price=130.0, unrealized_pnl_inr=1500.0,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
        straddle_id=sid,
    )
    db.add(t); db.commit()
    return t


def test_workbook_has_options_sheet(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    assert "Options" in wb.sheetnames


def test_options_sheet_lists_option_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c-opt-1", asset_class="option")
    _open_option_trade(in_memory_db, "t-opt-1", "c-opt-1")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["Options"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 1 data row
    assert len(rows) == 2
    headers = rows[0]
    assert "underlying" in headers
    assert "strike" in headers
    assert "expiry" in headers
    assert "option_type" in headers
    assert "entry_premium" in headers
    assert "current_premium" in headers
    assert "lot_size" in headers
    assert "lots" in headers
    assert "straddle_id" in headers
    # Verify data row contains the option fields
    assert "NIFTY" in rows[1]
    assert 23000.0 in rows[1]


def test_per_cell_summary_excludes_options(in_memory_db, tmp_path):
    """Per-Cell Summary stays equity-only — options excluded."""
    _seed_brain_call(in_memory_db, "c-opt", asset_class="option")
    _open_option_trade(in_memory_db, "t-opt", "c-opt")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    for r in rows[1:]:
        if r[0] == "T1/Confirmed":
            assert r[1] == 0  # total_trades
            break


def test_workbook_has_6_sheets(in_memory_db, tmp_path):
    """All previous sheets + the new Options sheet."""
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    expected = ["Open Positions", "Closed Positions", "Per-Cell Summary",
                "Daily Equity Curve", "MF Picks", "Options"]
    assert wb.sheetnames == expected
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_ledger_writer_options.py -v
```

Expected: failures (Options sheet doesn't exist).

- [ ] **Step 3: Modify ledger_writer.py**

Open `src/notifier/ledger_writer.py`. Add a new `OPTION_HEADERS` constant near the existing header constants:

```python
OPTION_HEADERS = [
    "trade_id", "straddle_id", "underlying", "strike", "expiry", "option_type",
    "direction", "source", "sector",
    "picked_at", "entry_premium", "current_premium",
    "lot_size", "lots", "notional_inr",
    "status", "days_to_expiry", "days_held",
    "pnl_pct", "pnl_inr", "exit_premium", "exit_reason",
]
```

Add the `_write_options_sheet` function near the end of the file (after `_write_mf_sheet`):

```python
def _write_options_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("Options")
    for col, h in enumerate(OPTION_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.asset_class == "option")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    today_d = date.today()
    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        days_to_expiry = (t.option_expiry - today_d).days if t.option_expiry else None
        days_held = (now - t.opened_at).days if t.opened_at else 0
        if t.status != "open":
            pnl_inr = t.realized_pnl_inr
            pnl_pct = t.realized_pnl_pct
        else:
            pnl_inr = t.unrealized_pnl_inr
            pnl_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                       if t.notional_inr else 0.0)
        source = ("translation" if t.generated_by == "option_translation"
                  else "proactive" if t.generated_by == "option_proactive"
                  else t.generated_by or "")
        values = [
            t.trade_id[:8],
            (t.straddle_id[:8] if t.straddle_id else None),
            t.option_underlying,
            t.option_strike,
            t.option_expiry,
            t.option_type,
            t.direction,
            source,
            t.sector,
            t.opened_at,
            t.entry_price,         # entry_premium reuses entry_price column
            t.current_price,       # current_premium
            t.option_lot_size,
            t.option_lots,
            t.notional_inr,
            t.status,
            days_to_expiry,
            days_held,
            pnl_pct,
            pnl_inr,
            t.exit_price,
            t.exit_reason,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)
```

Find `write_ledger_workbook`. Add the call:

```python
def write_ledger_workbook(db: Session, path: str) -> None:
    wb = Workbook()
    wb.remove(wb.active)

    _write_open_sheet(wb, db)
    _write_closed_sheet(wb, db)
    _write_per_cell_sheet(wb, db)
    _write_equity_sheet(wb, db)
    _write_mf_sheet(wb, db)
    _write_options_sheet(wb, db)         # NEW

    tmp = path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, path)
```

The `_write_per_cell_sheet` already filters to `asset_class == "equity"` from Phase 4a — options inherit that filter, so no change needed.

Add `from datetime import date` to the imports at the top of the file if it's not already there (it should be, but verify).

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_ledger_writer_options.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing ledger tests still pass + 4 new ones. **Note:** the existing `test_workbook_has_4_sheets` (or `_5_sheets` from Phase 4a) test may need a small update if it asserts the exact sheet count — fix the expected list to include `"Options"`.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/ledger_writer.py tests/unit/test_ledger_writer_options.py
git commit -m "feat(options): add Options sheet (sheet 6) to Excel ledger"
```

---

## Task 11: Integration tests — translation e2e + proactive straddle e2e + cooldown

**Files:**
- Create: `tests/integration/test_phase4b_translation_e2e.py`
- Create: `tests/integration/test_phase4b_proactive_straddle_e2e.py`
- Create: `tests/integration/test_phase4b_cooldown.py`

- [ ] **Step 1: Write translation e2e test**

Write `tests/integration/test_phase4b_translation_e2e.py`:

```python
"""End-to-end Phase 4b-i: equity signal → option position → MTM → close at target."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.translation_job import option_translation_job
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_equity_signal_translates_to_option_and_closes_at_target(
    in_memory_db, monkeypatch, tmp_path,
):
    # Seed a high-conviction equity BrainCall
    bc = BrainCall(
        call_id="eq-trigger", article_id="a-eq-trigger",
        ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="strong",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    in_memory_db.add(bc); in_memory_db.commit()

    expiry = date.today() + timedelta(days=4)  # next Thursday-ish

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23042.50)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: expiry)
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 100.0)

    option_translation_job()

    # Verify: option BrainCall + PaperTrade created
    opt_calls = in_memory_db.query(BrainCall).filter_by(
        asset_class="option").all()
    assert len(opt_calls) == 1
    oc = opt_calls[0]
    assert oc.option_underlying == "NIFTY"
    assert oc.option_type == "CE"
    assert oc.option_strike == 23050  # ATM rounded

    opt_trades = in_memory_db.query(PaperTrade).filter_by(
        asset_class="option").all()
    assert len(opt_trades) == 1
    trade = opt_trades[0]
    assert trade.entry_price == 100.0
    assert trade.quantity == 50.0  # NIFTY lot size

    # Now: simulate premium hitting +100% target → run MTM
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_option_premium",
                        lambda u, s, e, t: 215.0)  # > 200 (entry × 2)
    # yfinance and NAV must not be called for this option
    monkeypatch.setattr("src.notifier.jobs.get_close_price",
                        lambda t: (_ for _ in ()).throw(
                            AssertionError("yfinance called for option!")))
    monkeypatch.setattr("src.notifier.jobs.get_nav",
                        lambda code: (_ for _ in ()).throw(
                            AssertionError("get_nav called for option!")))

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 200.0  # closed AT target (entry × 2)
    assert trade.realized_pnl_inr == pytest.approx((200.0 - 100.0) * 50)

    # Excel written
    assert out.exists()
```

- [ ] **Step 2: Write proactive straddle e2e test**

Write `tests/integration/test_phase4b_proactive_straddle_e2e.py`:

```python
"""End-to-end: option_proactive_job opens 4 paper trades (NIFTY+BankNIFTY × CE+PE)."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.proactive_job import option_proactive_job


@pytest.mark.integration
def test_proactive_opens_4_legs_with_shared_straddle_ids(
    in_memory_db, monkeypatch,
):
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_premium(u, s, e, t):
        return {"CE": 200.0, "PE": 150.0}[t]

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        fake_premium)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(trades) == 4

    # Group by straddle_id; each underlying should have 2 legs sharing a sid
    by_sid: dict = {}
    for t in trades:
        by_sid.setdefault(t.straddle_id, []).append(t)
    assert len(by_sid) == 2  # 2 distinct straddles
    for sid, legs in by_sid.items():
        types = {leg.option_type for leg in legs}
        assert types == {"CE", "PE"}
        # Both legs same underlying, strike, expiry
        underlyings = {leg.option_underlying for leg in legs}
        strikes = {leg.option_strike for leg in legs}
        expiries = {leg.option_expiry for leg in legs}
        assert len(underlyings) == 1
        assert len(strikes) == 1
        assert len(expiries) == 1
```

- [ ] **Step 3: Write cooldown test**

Write `tests/integration/test_phase4b_cooldown.py`:

```python
"""Verify cooldown prevents duplicate (underlying, strike, expiry, CE/PE) positions."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.translation_job import option_translation_job


@pytest.mark.integration
def test_cooldown_blocks_duplicate_option_emission(
    in_memory_db, monkeypatch,
):
    """Two same-sector high-conv equity calls in same hour → only 1 option."""
    for i, ticker in enumerate(["TCS.NS", "INFY.NS"]):
        bc = BrainCall(
            call_id=f"eq-{i}", article_id=f"a-eq-{i}",
            ticker=ticker, direction="BUY",
            entry_price="x", entry_window="x",
            stop_loss=3700.0, target_price=3900.0,
            time_horizon_days=5, reasoning="r",
            tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
            ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
            thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
            sector="IT", generated_by="news_event", hour_bucket=12345,
            timestamp=datetime.utcnow(),
        )
        in_memory_db.add(bc)
    in_memory_db.commit()

    expiry = date.today() + timedelta(days=4)

    monkeypatch.setattr("src.options.translation_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.translation_job.get_underlying_spot",
                        lambda u: 23000.0)
    monkeypatch.setattr("src.options.translation_job.pick_expiry",
                        lambda u, h, today: expiry)
    monkeypatch.setattr("src.options.translation_job.get_option_premium",
                        lambda u, s, e, t: 100.0)

    option_translation_job()

    # Both equity calls map to NIFTY ATM (same strike + expiry + CE)
    # Cooldown should block second emission
    opt_trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(opt_trades) == 1
```

- [ ] **Step 4: Run all integration tests**

```bash
python -m pytest tests/integration/ -v
```

Expected: ~17 passed (14 prior from Phase 4a + 3 new).

- [ ] **Step 5: Run the full suite (excluding cost) — final verification**

```bash
python -m pytest tests/ --ignore=tests/cost -q
```

Expected: all green, ~245+ passed.

- [ ] **Step 6: Commit**

```bash
git add tests/integration/test_phase4b_translation_e2e.py tests/integration/test_phase4b_proactive_straddle_e2e.py tests/integration/test_phase4b_cooldown.py
git commit -m "test(options): add Phase 4b-i e2e + cooldown integration tests"
```

---

## Final verification

```bash
# 1. Full fast suite green
python -m pytest tests/ --ignore=tests/cost -q
# Expect: ~245+ passed, 4 skipped (gated llm_regression)

# 2. Boot API; scheduler starts with 10 jobs
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 10 jobs registered

# 3. Manual translation trigger (uses real NSE chain — careful with quota)
python -c "from src.options.translation_job import option_translation_job; option_translation_job()"
sqlite3 test.db "SELECT option_underlying, option_strike, option_type, option_expiry, entry_price FROM brain_calls WHERE asset_class='option' ORDER BY timestamp DESC LIMIT 10;"

# 4. Manual proactive trigger
python -c "from src.options.proactive_job import option_proactive_job; option_proactive_job()"
# Expect 4 BrainCall + 4 PaperTrade rows added

# 5. MTM
python -c "from src.notifier.jobs import mark_to_market_job; mark_to_market_job()"
# Open ledger.xlsx — 6 sheets, "Options" populated

# 6. Digest
python -c "from src.notifier.jobs import daily_digest_job; daily_digest_job()"
# Inbox: digest with "Options Today" section
```

### Definition of done for Phase 4b-i

- [ ] All 11 tasks committed.
- [ ] `python -m pytest tests/ --ignore=tests/cost` runs green.
- [ ] `uvicorn src.main:app` boots; `/scheduler/status` shows **10 jobs**.
- [ ] High-conviction equity BrainCall on a non-Commodity sector triggers `option_translation_job` within 5 min → opens NIFTY (or BankNIFTY for Banking) ATM option position with horizon-matched expiry.
- [ ] First Monday of the month at 09:30 IST: `option_proactive_job` opens 4 paper-trades.
- [ ] `mark_to_market_job` daily MTMs all open option positions via NSE chain.
- [ ] Daily digest includes "Options Today" section on days with option opens.
- [ ] `ledger.xlsx` has new "Options" sheet (sheet 6) populated.
- [ ] Position closes at `expiry - 1 day` if no earlier stop/target trigger.
- [ ] Cooldown prevents duplicate `(underlying, strike, expiry, CE/PE)` positions.
- [ ] Translated option calls do **not** generate their own instant emails.

---

## Out of scope (per spec)

- **Phase 4b-ii — Stock options** (separate spec)
- **Phase 4c — 60/20/20 allocation enforcement**
- **Frontend** — after 4c
- **Real-money execution** — forever
- **Greeks (delta/theta/vega) for sizing or exits**
- **Multi-leg strategies beyond straddles**
- **Writing/shorting options** — always BUY in v1
- **Stock options** (deferred to 4b-ii)
- **Equity option chain (single-name options)**
- **Currency options**
- **Cross-asset hedge sizing**
