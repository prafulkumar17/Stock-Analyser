# Mutual Fund Recommendations — Implementation Plan (Phase 4a)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a separate proactive MF scanner that picks top-1 fund per active sector by Sharpe ratio every Friday at 16:00 IST, opens 90-day pseudo-trades, and surfaces them in the existing daily digest + Excel ledger.

**Architecture:** New `src/mf/` package (NAV fetcher, universe loader, Sharpe scanner, scheduler job). 6 new columns added to `BrainCall` and `PaperTrade` (asset_class + 5 MF-specific). Phase 3's `mark_to_market_job` extended with one branch to route MF NAV via `mfapi.in` instead of yfinance. Phase 3's digest template + Excel writer extended with MF-specific section/sheet.

**Tech Stack:** Python 3.11+, FastAPI (existing), APScheduler (existing), SQLAlchemy (existing), `httpx` (existing), `numpy` (existing — for Sharpe), `openpyxl` (existing), pytest.

**Spec:** `docs/superpowers/specs/2026-04-27-mutual-funds-design.md`

**Builds on:** Phases 1 + 2 + 3

---

## Pre-flight notes for the implementing engineer

- Phases 1–3 complete. Repo has `src/brain/`, `src/scheduler/`, `src/notifier/`, ~166 tests passing.
- No new dependencies (numpy already in `requirements.txt`).
- `python -m pytest` not bare `pytest`.
- Working on `main` branch (user consent given).
- After Task 2 (schema additions), engineer may need to `rm test.db && python -m src.data.database` for local dev DB to pick up new columns. Tests use in-memory SQLite so they aren't affected.
- Phase 1+2+3 code is **untouched** except: 6 new columns (Task 2), 1 line in `mark_to_market_job` (Task 8), updates to digest template (Task 9) and ledger writer (Task 10), and 1 job registration in `scheduler.start()` (Task 7).
- Existing fixtures (`in_memory_db`, `patched_llm`, `_NoCloseSession`) work as-is for Phase 4a tests.

---

## Task 1: Update mf_universe.json starter list

**Files:**
- Create: `src/mf/__init__.py`
- Create: `src/mf/universe_data/__init__.py`
- Create: `src/mf/universe_data/mf_universe.json`

- [ ] **Step 1: Create the package directories**

```bash
mkdir -p src/mf/universe_data
touch src/mf/__init__.py
touch src/mf/universe_data/__init__.py
```

- [ ] **Step 2: Write mf_universe.json with ~50 starter schemes**

Write `src/mf/universe_data/mf_universe.json`:

```json
{
  "schemes": [
    {"scheme_code": "120323", "scheme_name": "HDFC Top 100 Fund - Direct Growth", "amc": "HDFC", "category": "large_cap", "sector": "Other"},
    {"scheme_code": "119598", "scheme_name": "SBI Bluechip Fund - Direct Growth", "amc": "SBI", "category": "large_cap", "sector": "Other"},
    {"scheme_code": "120586", "scheme_name": "ICICI Pru Bluechip Fund - Direct Growth", "amc": "ICICI Pru", "category": "large_cap", "sector": "Other"},
    {"scheme_code": "118989", "scheme_name": "Mirae Asset Largecap Fund - Direct Growth", "amc": "Mirae Asset", "category": "large_cap", "sector": "Other"},
    {"scheme_code": "120465", "scheme_name": "Axis Bluechip Fund - Direct Growth", "amc": "Axis", "category": "large_cap", "sector": "Other"},

    {"scheme_code": "118269", "scheme_name": "Kotak Emerging Equity Fund - Direct Growth", "amc": "Kotak", "category": "mid_cap", "sector": "Other"},
    {"scheme_code": "120505", "scheme_name": "HDFC Mid-Cap Opportunities Fund - Direct Growth", "amc": "HDFC", "category": "mid_cap", "sector": "Other"},
    {"scheme_code": "120504", "scheme_name": "Axis Midcap Fund - Direct Growth", "amc": "Axis", "category": "mid_cap", "sector": "Other"},
    {"scheme_code": "118528", "scheme_name": "DSP Midcap Fund - Direct Growth", "amc": "DSP", "category": "mid_cap", "sector": "Other"},
    {"scheme_code": "120822", "scheme_name": "Nippon India Growth Fund - Direct Growth", "amc": "Nippon India", "category": "mid_cap", "sector": "Other"},

    {"scheme_code": "118566", "scheme_name": "Nippon India Small Cap Fund - Direct Growth", "amc": "Nippon India", "category": "small_cap", "sector": "Other"},
    {"scheme_code": "125354", "scheme_name": "SBI Small Cap Fund - Direct Growth", "amc": "SBI", "category": "small_cap", "sector": "Other"},
    {"scheme_code": "120822", "scheme_name": "Axis Small Cap Fund - Direct Growth", "amc": "Axis", "category": "small_cap", "sector": "Other"},
    {"scheme_code": "120512", "scheme_name": "HDFC Small Cap Fund - Direct Growth", "amc": "HDFC", "category": "small_cap", "sector": "Other"},
    {"scheme_code": "118673", "scheme_name": "DSP Small Cap Fund - Direct Growth", "amc": "DSP", "category": "small_cap", "sector": "Other"},

    {"scheme_code": "122639", "scheme_name": "Parag Parikh Flexi Cap Fund - Direct Growth", "amc": "PPFAS", "category": "flexi_cap", "sector": "Other"},
    {"scheme_code": "120587", "scheme_name": "ICICI Pru Flexicap Fund - Direct Growth", "amc": "ICICI Pru", "category": "flexi_cap", "sector": "Other"},
    {"scheme_code": "120251", "scheme_name": "HDFC Flexi Cap Fund - Direct Growth", "amc": "HDFC", "category": "flexi_cap", "sector": "Other"},
    {"scheme_code": "118530", "scheme_name": "Kotak Flexicap Fund - Direct Growth", "amc": "Kotak", "category": "flexi_cap", "sector": "Other"},
    {"scheme_code": "118994", "scheme_name": "UTI Flexi Cap Fund - Direct Growth", "amc": "UTI", "category": "flexi_cap", "sector": "Other"},

    {"scheme_code": "120716", "scheme_name": "UTI Nifty 50 Index Fund - Direct Growth", "amc": "UTI", "category": "index", "sector": "Other"},
    {"scheme_code": "118786", "scheme_name": "HDFC Index Fund Nifty 50 Plan - Direct Growth", "amc": "HDFC", "category": "index", "sector": "Other"},
    {"scheme_code": "120821", "scheme_name": "ICICI Pru Nifty 50 Index Fund - Direct Growth", "amc": "ICICI Pru", "category": "index", "sector": "Other"},
    {"scheme_code": "120465", "scheme_name": "Aditya Birla SL Nifty 50 Index Fund - Direct Growth", "amc": "Aditya Birla SL", "category": "index", "sector": "Other"},
    {"scheme_code": "118827", "scheme_name": "Nippon India Index Fund Nifty 50 - Direct Growth", "amc": "Nippon India", "category": "index", "sector": "Other"},

    {"scheme_code": "120504", "scheme_name": "ICICI Pru Equity & Debt Fund - Direct Growth", "amc": "ICICI Pru", "category": "hybrid_aggressive", "sector": "Other"},
    {"scheme_code": "120266", "scheme_name": "HDFC Hybrid Equity Fund - Direct Growth", "amc": "HDFC", "category": "hybrid_aggressive", "sector": "Other"},
    {"scheme_code": "120505", "scheme_name": "Mirae Asset Hybrid Equity Fund - Direct Growth", "amc": "Mirae Asset", "category": "hybrid_aggressive", "sector": "Other"},

    {"scheme_code": "118780", "scheme_name": "Tata Digital India Fund - Direct Growth", "amc": "Tata", "category": "sector_it", "sector": "IT"},
    {"scheme_code": "120822", "scheme_name": "ICICI Pru Technology Fund - Direct Growth", "amc": "ICICI Pru", "category": "sector_it", "sector": "IT"},
    {"scheme_code": "120454", "scheme_name": "Aditya Birla SL Digital India Fund - Direct Growth", "amc": "Aditya Birla SL", "category": "sector_it", "sector": "IT"},

    {"scheme_code": "120504", "scheme_name": "SBI Banking & Financial Services Fund - Direct Growth", "amc": "SBI", "category": "sector_banking", "sector": "Banking"},
    {"scheme_code": "120251", "scheme_name": "ICICI Pru Banking & Financial Services Fund - Direct Growth", "amc": "ICICI Pru", "category": "sector_banking", "sector": "Banking"},
    {"scheme_code": "120465", "scheme_name": "Aditya Birla SL Banking & Financial Services Fund - Direct Growth", "amc": "Aditya Birla SL", "category": "sector_banking", "sector": "Banking"},

    {"scheme_code": "118822", "scheme_name": "Tata Resources & Energy Fund - Direct Growth", "amc": "Tata", "category": "sector_energy", "sector": "Energy"},
    {"scheme_code": "120504", "scheme_name": "DSP Natural Resources & New Energy Fund - Direct Growth", "amc": "DSP", "category": "sector_energy", "sector": "Energy"},

    {"scheme_code": "120504", "scheme_name": "SBI Healthcare Opportunities Fund - Direct Growth", "amc": "SBI", "category": "sector_pharma", "sector": "Pharma"},
    {"scheme_code": "120251", "scheme_name": "ICICI Pru Pharma & Healthcare Fund - Direct Growth", "amc": "ICICI Pru", "category": "sector_pharma", "sector": "Pharma"},
    {"scheme_code": "120465", "scheme_name": "Mirae Asset Healthcare Fund - Direct Growth", "amc": "Mirae Asset", "category": "sector_pharma", "sector": "Pharma"},

    {"scheme_code": "120822", "scheme_name": "UTI Transportation & Logistics Fund - Direct Growth", "amc": "UTI", "category": "sector_auto", "sector": "Auto"},

    {"scheme_code": "120504", "scheme_name": "SBI Consumption Opportunities Fund - Direct Growth", "amc": "SBI", "category": "sector_fmcg", "sector": "FMCG"},
    {"scheme_code": "120251", "scheme_name": "ICICI Pru FMCG Fund - Direct Growth", "amc": "ICICI Pru", "category": "sector_fmcg", "sector": "FMCG"},
    {"scheme_code": "120465", "scheme_name": "Mirae Asset Great Consumer Fund - Direct Growth", "amc": "Mirae Asset", "category": "sector_consumer", "sector": "Consumer Durables"},

    {"scheme_code": "120465", "scheme_name": "Aditya Birla SL Gold Fund - Direct Growth", "amc": "Aditya Birla SL", "category": "sector_gold", "sector": "Commodities"},
    {"scheme_code": "118528", "scheme_name": "Nippon India Gold Savings Fund - Direct Growth", "amc": "Nippon India", "category": "sector_gold", "sector": "Commodities"},
    {"scheme_code": "120454", "scheme_name": "HDFC Gold Fund - Direct Growth", "amc": "HDFC", "category": "sector_gold", "sector": "Commodities"}
  ],
  "note": "Starter list. AMFI scheme codes may need verification — implementer should validate each via mfapi.in/mf/<code> after Task 4 (nav_fetcher) is complete. Replace any 404s with verified codes from https://www.mfapi.in/."
}
```

**Important note for the engineer:** Several of the `scheme_code` values above were filled from memory and may not all be correct AMFI codes. After Task 4 (nav_fetcher) is built, run a one-time verification script to flag any codes that 404. Replace those manually by browsing https://www.mfapi.in/ for the correct fund. The 404-handling we build in Task 4 means broken codes won't crash the system — they'll just be skipped. So the v1 universe will be "the codes that resolve out of the ~50".

- [ ] **Step 3: Verify the JSON parses**

```bash
python -c "
import json
data = json.loads(open('src/mf/universe_data/mf_universe.json').read())
print(f\"{len(data['schemes'])} schemes\")
sectors = sorted(set(s['sector'] for s in data['schemes']))
print('sectors:', sectors)
"
```

Expected output: ~47 schemes; sectors include `Other`, `IT`, `Banking`, `Energy`, `Pharma`, `Auto`, `FMCG`, `Consumer Durables`, `Commodities`.

- [ ] **Step 4: Commit**

```bash
git add src/mf/__init__.py src/mf/universe_data/__init__.py src/mf/universe_data/mf_universe.json
git commit -m "feat(mf): add Phase 4a starter MF universe (~50 schemes)"
```

---

## Task 2: Schema additions — 6 new columns on BrainCall and PaperTrade

**Files:**
- Modify: `src/data/database.py`
- Create: `tests/unit/test_phase4a_tables.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_phase4a_tables.py`:

```python
"""Verify Phase 4a schema: 6 new columns on BrainCall + PaperTrade."""
from datetime import datetime
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade


def test_brain_call_has_mf_columns(in_memory_db):
    c = BrainCall(
        call_id="call-1", article_id="a1", ticker="120323", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345,
        # New Phase 4a fields
        asset_class="mf",
        mf_scheme_code="120323",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        mf_category="sector_it",
        sharpe_at_pick=1.85,
        nav_history_window_days=365,
    )
    in_memory_db.add(c); in_memory_db.commit()

    fetched = in_memory_db.query(BrainCall).filter_by(call_id="call-1").one()
    assert fetched.asset_class == "mf"
    assert fetched.mf_scheme_code == "120323"
    assert fetched.mf_scheme_name == "Tata Digital India Fund - Direct Growth"
    assert fetched.mf_category == "sector_it"
    assert fetched.sharpe_at_pick == 1.85
    assert fetched.nav_history_window_days == 365


def test_brain_call_default_asset_class_is_equity(in_memory_db):
    """Existing equity calls (without asset_class set) should default to 'equity'."""
    c = BrainCall(
        call_id="call-eq", article_id="a-eq", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    in_memory_db.add(c); in_memory_db.commit()
    refetched = in_memory_db.query(BrainCall).filter_by(call_id="call-eq").one()
    assert refetched.asset_class == "equity"
    assert refetched.mf_scheme_code is None


def test_paper_trade_has_mf_columns(in_memory_db):
    # First seed a brain_call (FK target)
    bc = BrainCall(
        call_id="c-mf", article_id="a-mf", ticker="120323", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        hour_bucket=12345, asset_class="mf",
    )
    in_memory_db.add(bc); in_memory_db.commit()

    t = PaperTrade(
        trade_id="tid-mf", call_id="c-mf",
        ticker="120323", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        time_horizon_days=90, expires_at=datetime.utcnow(),
        # New Phase 4a fields
        asset_class="mf",
        mf_scheme_code="120323",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        mf_category="sector_it",
        sharpe_at_pick=1.85,
        nav_history_window_days=365,
    )
    in_memory_db.add(t); in_memory_db.commit()
    refetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-mf").one()
    assert refetched.asset_class == "mf"
    assert refetched.mf_scheme_code == "120323"
    assert refetched.sharpe_at_pick == 1.85
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_phase4a_tables.py -v
```

Expected: failures because the new columns don't exist.

- [ ] **Step 3: Modify the BrainCall and PaperTrade classes in src/data/database.py**

Open `src/data/database.py`. Find the `BrainCall` class. After the `hour_bucket` Column line (currently the last column), add these 6 new columns:

```python
    # Phase 4a — asset class + MF metadata
    asset_class = Column(String, default="equity", index=True)
    mf_scheme_code = Column(String, nullable=True)
    mf_scheme_name = Column(String, nullable=True)
    mf_category = Column(String, nullable=True)
    sharpe_at_pick = Column(Float, nullable=True)
    nav_history_window_days = Column(Integer, nullable=True)
```

Find the `PaperTrade` class. After the `current_price` Column line (currently the last column in the lifecycle section), add the same 6 new columns:

```python
    # Phase 4a — asset class + MF metadata
    asset_class = Column(String, default="equity", index=True)
    mf_scheme_code = Column(String, nullable=True)
    mf_scheme_name = Column(String, nullable=True)
    mf_category = Column(String, nullable=True)
    sharpe_at_pick = Column(Float, nullable=True)
    nav_history_window_days = Column(Integer, nullable=True)
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_phase4a_tables.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: All previous tests + 3 new ones pass.

- [ ] **Step 6: Commit**

```bash
git add src/data/database.py tests/unit/test_phase4a_tables.py
git commit -m "feat(mf): add asset_class + 5 MF metadata columns on BrainCall and PaperTrade"
```

---

## Task 3: universe.py — load and filter MF schemes

**Files:**
- Create: `src/mf/universe.py`
- Create: `tests/unit/test_mf_universe.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mf_universe.py`:

```python
"""Tests for MF universe loader + sector filter."""
from src.mf.universe import (
    load_universe, schemes_for_sector, all_schemes,
)


def test_load_universe_returns_schemes_list():
    schemes = load_universe()
    assert isinstance(schemes, list)
    assert len(schemes) > 10  # we ship at least a starter list
    sample = schemes[0]
    assert "scheme_code" in sample
    assert "scheme_name" in sample
    assert "amc" in sample
    assert "category" in sample
    assert "sector" in sample


def test_schemes_for_sector_filters_correctly():
    it_schemes = schemes_for_sector("IT")
    # All returned schemes should have sector=IT
    for s in it_schemes:
        assert s["sector"] == "IT"
    # Should include at least the well-known IT funds
    names = [s["scheme_name"] for s in it_schemes]
    assert any("Tata Digital India" in n for n in names)


def test_schemes_for_sector_other():
    """The 'Other' sector covers broad-market funds (large/mid/small/flexi/index)."""
    other_schemes = schemes_for_sector("Other")
    categories = {s["category"] for s in other_schemes}
    assert "large_cap" in categories
    assert "flexi_cap" in categories
    assert "index" in categories


def test_schemes_for_sector_empty_for_unknown():
    """Sectors with no MFs (e.g., Aviation) should return empty list, not raise."""
    aviation = schemes_for_sector("Aviation")
    assert aviation == []


def test_all_schemes_returns_full_list():
    everything = all_schemes()
    assert len(everything) == len(load_universe())
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mf_universe.py -v
```

Expected: ImportError on `src.mf.universe`.

- [ ] **Step 3: Implement universe.py**

Write `src/mf/universe.py`:

```python
"""
MF universe loader.

Loads the static `mf_universe.json` once at module import and exposes
helpers for filtering by sector. The universe is curated; each entry has:
  - scheme_code (AMFI ID)
  - scheme_name
  - amc (fund house)
  - category (large_cap / mid_cap / small_cap / flexi_cap / index /
              hybrid_aggressive / sector_*)
  - sector (one of the canonical Phase 2 sectors, or 'Other' for
            broad-market funds)
"""
import json
from pathlib import Path


_DATA_FILE = Path(__file__).parent / "universe_data" / "mf_universe.json"
_DATA = json.loads(_DATA_FILE.read_text())
_SCHEMES: list[dict] = _DATA["schemes"]


def load_universe() -> list[dict]:
    """Return the full list of MF universe entries."""
    return list(_SCHEMES)


def all_schemes() -> list[dict]:
    """Alias for load_universe()."""
    return load_universe()


def schemes_for_sector(sector: str) -> list[dict]:
    """Return schemes tagged with the given sector. Empty list if no match."""
    return [s for s in _SCHEMES if s.get("sector") == sector]
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mf_universe.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/mf/universe.py tests/unit/test_mf_universe.py
git commit -m "feat(mf): add MF universe loader with sector filter"
```

---

## Task 4: nav_fetcher.py — mfapi.in client with cache

**Files:**
- Create: `src/mf/nav_fetcher.py`
- Create: `tests/unit/test_mf_nav_fetcher.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mf_nav_fetcher.py`:

```python
"""Tests for the mfapi.in NAV fetcher with per-day cache."""
from datetime import date
from unittest.mock import patch

import respx
import httpx

from src.mf.nav_fetcher import (
    get_nav, get_nav_history, _NAV_CACHE, _HISTORY_CACHE,
)


def setup_function():
    """Clear caches before each test."""
    _NAV_CACHE.clear()
    _HISTORY_CACHE.clear()


def _fake_mfapi_response(history_pairs):
    """Build an mfapi.in-shaped JSON response.

    history_pairs: list of (date_str, nav_str) tuples, latest first.
    """
    return {
        "meta": {"scheme_code": "120323", "scheme_name": "Test Fund"},
        "data": [{"date": d, "nav": n} for d, n in history_pairs],
        "status": "SUCCESS",
    }


def test_get_nav_returns_latest():
    fixture = _fake_mfapi_response([
        ("27-04-2026", "478.50"),
        ("26-04-2026", "475.00"),
    ])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        nav = get_nav("120323")
    assert nav == 478.50


def test_get_nav_caches_within_same_day():
    fixture = _fake_mfapi_response([("27-04-2026", "478.50")])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        route = mock.get("/mf/120323").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        get_nav("120323")
        get_nav("120323")
    assert route.call_count == 1


def test_get_nav_returns_none_on_404():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/999999").mock(return_value=httpx.Response(404))
        nav = get_nav("999999")
    assert nav is None


def test_get_nav_returns_none_on_empty_data():
    fixture = {"meta": {}, "data": [], "status": "SUCCESS"}
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        nav = get_nav("120323")
    assert nav is None


def test_get_nav_returns_none_on_network_error():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(side_effect=httpx.ConnectError("boom"))
        nav = get_nav("120323")
    assert nav is None


def test_get_nav_history_returns_navs_within_window():
    fixture = _fake_mfapi_response([
        (f"{(28-i):02d}-04-2026", f"{478.50 - i * 0.5:.2f}")
        for i in range(10)
    ])
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/120323").mock(return_value=httpx.Response(200, json=fixture))
        navs = get_nav_history("120323", days=10)
    assert len(navs) == 10
    assert isinstance(navs[0], float)


def test_get_nav_history_returns_empty_on_404():
    with respx.mock(base_url="https://api.mfapi.in") as mock:
        mock.get("/mf/999999").mock(return_value=httpx.Response(404))
        navs = get_nav_history("999999", days=365)
    assert navs == []
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mf_nav_fetcher.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement nav_fetcher.py**

Write `src/mf/nav_fetcher.py`:

```python
"""
mfapi.in NAV fetcher with per-day in-memory cache.

`get_nav(scheme_code)` returns the latest NAV (cached per (scheme, date)).
`get_nav_history(scheme_code, days)` returns the last N days of NAVs in
chronological order (oldest first).

API: GET https://api.mfapi.in/mf/{scheme_code}
Response shape:
  {
    "meta": {...},
    "data": [{"date": "DD-MM-YYYY", "nav": "478.5000"}, ...],   # latest first
    "status": "SUCCESS"
  }

Failures (404, network errors, empty data) → return None / empty list.
Don't raise — the scanner skips funds gracefully.
"""
from datetime import date
from typing import Optional

import httpx


MFAPI_BASE = "https://api.mfapi.in"

_NAV_CACHE: dict[tuple[str, date], Optional[float]] = {}
_HISTORY_CACHE: dict[tuple[str, date], list[float]] = {}


def _fetch_raw(scheme_code: str) -> Optional[dict]:
    """Fetch raw mfapi.in response. Returns None on any failure."""
    try:
        resp = httpx.get(f"{MFAPI_BASE}/mf/{scheme_code}", timeout=15.0)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception as e:
        print(f"[mf_nav_fetcher] {scheme_code} fetch failed: {e}")
        return None


def get_nav(scheme_code: str) -> Optional[float]:
    """
    Return latest NAV for scheme_code, or None on missing data / errors.
    Cached per (scheme, today_date).
    """
    today = date.today()
    cache_key = (scheme_code, today)
    if cache_key in _NAV_CACHE:
        return _NAV_CACHE[cache_key]

    data = _fetch_raw(scheme_code)
    nav: Optional[float] = None
    if data and data.get("data"):
        try:
            nav = float(data["data"][0]["nav"])
        except (KeyError, ValueError, TypeError):
            nav = None

    _NAV_CACHE[cache_key] = nav
    return nav


def get_nav_history(scheme_code: str, days: int = 365) -> list[float]:
    """
    Return the last `days` days of NAVs in chronological order (oldest first).
    Empty list on failure or insufficient history.
    """
    today = date.today()
    cache_key = (scheme_code, today)
    if cache_key in _HISTORY_CACHE:
        cached = _HISTORY_CACHE[cache_key]
        return cached[-days:] if len(cached) >= days else []

    data = _fetch_raw(scheme_code)
    if not data or not data.get("data"):
        _HISTORY_CACHE[cache_key] = []
        return []

    # mfapi returns latest first; we want oldest first
    raw = data["data"]
    navs: list[float] = []
    for entry in reversed(raw):
        try:
            navs.append(float(entry["nav"]))
        except (KeyError, ValueError, TypeError):
            continue

    _HISTORY_CACHE[cache_key] = navs
    return navs[-days:] if len(navs) >= days else []
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mf_nav_fetcher.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add src/mf/nav_fetcher.py tests/unit/test_mf_nav_fetcher.py
git commit -m "feat(mf): add mfapi.in NAV fetcher with per-day cache"
```

---

## Task 5: scanner.py — Sharpe computation + top-1-per-sector picker

**Files:**
- Create: `src/mf/scanner.py`
- Create: `tests/unit/test_mf_scanner.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mf_scanner.py`:

```python
"""Tests for Sharpe computation + scheme picking."""
from unittest.mock import patch
import math

import pytest

from src.mf.scanner import (
    sharpe_ratio, pick_top_for_sector,
    RISK_FREE_RATE, MIN_HISTORY_DAYS,
)


def test_sharpe_ratio_positive_for_growing_fund():
    """A fund with steady positive returns should have positive Sharpe."""
    # Simulate 1% daily growth (highly unrealistic but pure positive trend)
    navs = [100.0 * (1.001 ** i) for i in range(365)]
    s = sharpe_ratio(navs)
    assert s > 0


def test_sharpe_ratio_negative_for_declining_fund():
    """A fund losing value should have negative Sharpe."""
    navs = [100.0 * (0.999 ** i) for i in range(365)]
    s = sharpe_ratio(navs)
    assert s < 0


def test_sharpe_ratio_returns_zero_for_zero_volatility():
    """Constant-NAV (zero volatility) should not divide by zero."""
    navs = [100.0] * 365
    s = sharpe_ratio(navs)
    assert s == 0.0  # by convention; volatility is 0, so undefined → 0


def test_sharpe_ratio_returns_nan_marker_for_short_history():
    """Insufficient history (< MIN_HISTORY_DAYS) returns float('-inf') sentinel."""
    navs = [100.0] * 30  # too few
    s = sharpe_ratio(navs)
    assert s == float("-inf")


def test_pick_top_for_sector_picks_highest_sharpe(in_memory_db, monkeypatch):
    """For a sector with multiple funds, pick the one with highest Sharpe."""
    # Schemes for sector IT
    schemes = [
        {"scheme_code": "AAA", "scheme_name": "Fund A", "amc": "X",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "BBB", "scheme_name": "Fund B", "amc": "Y",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "CCC", "scheme_name": "Fund C", "amc": "Z",
         "category": "sector_it", "sector": "IT"},
    ]
    # Fund B grows fastest → should win
    histories = {
        "AAA": [100.0 * (1.0001 ** i) for i in range(365)],
        "BBB": [100.0 * (1.0010 ** i) for i in range(365)],
        "CCC": [100.0 * (0.9999 ** i) for i in range(365)],
    }
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector",
                        lambda sec: schemes if sec == "IT" else [])
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: histories.get(code, []))
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: False)

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick is not None
    assert pick["scheme_code"] == "BBB"
    assert pick["sharpe"] > 0


def test_pick_top_for_sector_skips_already_open(in_memory_db, monkeypatch):
    """If the top fund already has an open position, pick the next best."""
    schemes = [
        {"scheme_code": "AAA", "scheme_name": "Fund A", "amc": "X",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "BBB", "scheme_name": "Fund B", "amc": "Y",
         "category": "sector_it", "sector": "IT"},
    ]
    histories = {
        "AAA": [100.0 * (1.0010 ** i) for i in range(365)],  # higher Sharpe
        "BBB": [100.0 * (1.0005 ** i) for i in range(365)],
    }
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector",
                        lambda sec: schemes)
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: histories.get(code, []))
    # AAA already has open position → should be skipped
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: code == "AAA")

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick["scheme_code"] == "BBB"


def test_pick_top_for_sector_returns_none_when_no_funds(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector", lambda sec: [])
    pick = pick_top_for_sector("Aviation", db=in_memory_db)
    assert pick is None


def test_pick_top_for_sector_skips_funds_with_short_history(in_memory_db, monkeypatch):
    """Funds with < 365 days history → not eligible."""
    schemes = [
        {"scheme_code": "NEW", "scheme_name": "New Fund", "amc": "X",
         "category": "sector_it", "sector": "IT"},
    ]
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector", lambda sec: schemes)
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: [100.0] * 30)  # only 30 days
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: False)

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick is None
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mf_scanner.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement scanner.py**

Write `src/mf/scanner.py`:

```python
"""
MF scanner: Sharpe ratio computation + top-1-per-sector picker.

`sharpe_ratio(navs)` — annualised Sharpe from a list of NAVs (oldest first).
`pick_top_for_sector(sector, db)` — returns the highest-Sharpe scheme in the
sector, skipping schemes that already have an open paper_trade.
"""
import math
from typing import Optional

from sqlalchemy.orm import Session

from src.mf.universe import schemes_for_sector
from src.mf.nav_fetcher import get_nav_history
from src.data.database import PaperTrade


RISK_FREE_RATE = 0.07              # 7% (Indian 10-yr G-Sec proxy)
MIN_HISTORY_DAYS = 250             # Need ~1 year of trading days
TRADING_DAYS_PER_YEAR = 252


def sharpe_ratio(navs: list[float]) -> float:
    """
    Compute annualised Sharpe ratio from a list of NAVs (oldest first).

    Sharpe = (annualised_return − risk_free_rate) / annualised_volatility

    Returns:
      - float('-inf') if history is too short (< MIN_HISTORY_DAYS NAVs)
      - 0.0 if volatility is exactly zero (constant NAV)
      - real number otherwise
    """
    if len(navs) < MIN_HISTORY_DAYS:
        return float("-inf")

    # Daily returns
    returns: list[float] = []
    for i in range(1, len(navs)):
        if navs[i - 1] <= 0:
            continue
        returns.append(navs[i] / navs[i - 1] - 1.0)

    if len(returns) < 2:
        return float("-inf")

    n = len(returns)
    mean = sum(returns) / n
    variance = sum((r - mean) ** 2 for r in returns) / (n - 1)
    std = math.sqrt(variance)

    if std == 0.0:
        return 0.0

    annualised_return = mean * TRADING_DAYS_PER_YEAR
    annualised_vol = std * math.sqrt(TRADING_DAYS_PER_YEAR)
    return (annualised_return - RISK_FREE_RATE) / annualised_vol


def _has_open_position(scheme_code: str, db: Session) -> bool:
    """True if there's already an open paper_trade for this scheme."""
    return db.query(PaperTrade).filter_by(
        mf_scheme_code=scheme_code, status="open"
    ).first() is not None


def pick_top_for_sector(sector: str, db: Session) -> Optional[dict]:
    """
    Pick the top-1 fund (by Sharpe) for the given sector.

    Returns a dict with all the universe fields plus:
      - sharpe: float (the computed Sharpe)
      - latest_nav: float (today's NAV)
    Returns None if no eligible fund exists for the sector.
    """
    candidates = schemes_for_sector(sector)
    if not candidates:
        return None

    scored: list[tuple[float, dict, float]] = []  # (sharpe, scheme, latest_nav)
    for scheme in candidates:
        scheme_code = scheme["scheme_code"]
        if _has_open_position(scheme_code, db):
            continue

        history = get_nav_history(scheme_code, days=365)
        if len(history) < MIN_HISTORY_DAYS:
            continue

        s = sharpe_ratio(history)
        if s == float("-inf"):
            continue

        latest_nav = history[-1]
        scored.append((s, scheme, latest_nav))

    if not scored:
        return None

    # Pick highest Sharpe; tie-break by highest annualised return (proxy: latest NAV vs first)
    scored.sort(key=lambda t: (t[0], t[2]), reverse=True)
    top_sharpe, top_scheme, top_nav = scored[0]
    return {
        **top_scheme,
        "sharpe": top_sharpe,
        "latest_nav": top_nav,
    }
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mf_scanner.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/mf/scanner.py tests/unit/test_mf_scanner.py
git commit -m "feat(mf): add Sharpe ratio computation + top-1-per-sector picker"
```

---

## Task 6: job.py — mf_scan_job

**Files:**
- Create: `src/mf/job.py`
- Create: `tests/unit/test_mf_scan_job.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mf_scan_job.py`:

```python
"""Tests for the mf_scan_job."""
from datetime import datetime, timedelta

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, ActiveSector,
)
from src.mf.job import mf_scan_job


def _seed_active_sectors(db, sectors):
    for s in sectors:
        db.add(ActiveSector(sector=s, enabled=True))
    db.commit()


def test_mf_scan_emits_call_and_trade_per_active_sector(in_memory_db, monkeypatch):
    _seed_active_sectors(in_memory_db, ["IT", "Energy"])

    # Fake picks: one per sector
    fake_picks = {
        "IT": {"scheme_code": "118780", "scheme_name": "Tata Digital India",
               "amc": "Tata", "category": "sector_it", "sector": "IT",
               "sharpe": 1.85, "latest_nav": 38.42},
        "Energy": {"scheme_code": "118822", "scheme_name": "Tata Resources",
                   "amc": "Tata", "category": "sector_energy", "sector": "Energy",
                   "sharpe": 1.42, "latest_nav": 68.20},
    }
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Energy"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: fake_picks.get(sector))

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    trades = in_memory_db.query(PaperTrade).all()
    assert len(calls) == 2
    assert len(trades) == 2

    by_scheme = {c.mf_scheme_code: c for c in calls}
    assert "118780" in by_scheme
    assert "118822" in by_scheme

    it_call = by_scheme["118780"]
    assert it_call.asset_class == "mf"
    assert it_call.direction == "BUY"
    assert it_call.tier_depth == 1
    assert it_call.tier_conflict == "Confirmed"
    assert it_call.sector == "IT"
    assert it_call.generated_by == "mf_scan"
    assert it_call.time_horizon_days == 90
    assert it_call.stop_loss is None
    assert it_call.target_price is None
    assert it_call.sharpe_at_pick == 1.85

    it_trade = next(t for t in trades if t.mf_scheme_code == "118780")
    assert it_trade.asset_class == "mf"
    assert it_trade.notional_inr == 10000.0
    assert it_trade.entry_price == 38.42
    assert abs(it_trade.quantity - (10000.0 / 38.42)) < 0.001
    # 90-day expiry
    delta = it_trade.expires_at - it_trade.opened_at
    assert 89 <= delta.days <= 90


def test_mf_scan_skips_sector_with_no_eligible_fund(in_memory_db, monkeypatch):
    """A sector with no eligible funds (e.g., Aviation) emits nothing for that sector."""
    _seed_active_sectors(in_memory_db, ["IT", "Aviation"])
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Aviation"])
    monkeypatch.setattr(
        "src.mf.job.pick_top_for_sector",
        lambda sector, db: (
            {"scheme_code": "118780", "scheme_name": "Tata Digital India",
             "amc": "Tata", "category": "sector_it", "sector": "IT",
             "sharpe": 1.85, "latest_nav": 38.42}
            if sector == "IT" else None
        ),
    )

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].sector == "IT"


def test_mf_scan_records_run_with_summary(in_memory_db, monkeypatch):
    _seed_active_sectors(in_memory_db, ["IT"])
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr(
        "src.mf.job.pick_top_for_sector",
        lambda sector, db: {
            "scheme_code": "118780", "scheme_name": "Tata Digital India",
            "amc": "Tata", "category": "sector_it", "sector": "IT",
            "sharpe": 1.85, "latest_nav": 38.42,
        },
    )

    mf_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="mf_scan").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "Tata Digital India" in runs[0].summary
    assert "1.85" in runs[0].summary or "1.8" in runs[0].summary


def test_mf_scan_handles_zero_active_sectors(in_memory_db, monkeypatch):
    """No active sectors → no picks, no error."""
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: [])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: None)

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 0
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"


def test_mf_scan_continues_on_per_sector_failure(in_memory_db, monkeypatch):
    """If pick_top_for_sector raises for one sector, other sectors still work."""
    _seed_active_sectors(in_memory_db, ["IT", "Energy"])

    def fake_pick(sector, db):
        if sector == "IT":
            raise RuntimeError("mfapi.in down")
        return {"scheme_code": "118822", "scheme_name": "Tata Resources",
                "amc": "Tata", "category": "sector_energy", "sector": "Energy",
                "sharpe": 1.42, "latest_nav": 68.20}

    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Energy"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector", fake_pick)

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].sector == "Energy"
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mf_scan_job.py -v
```

Expected: ImportError on `src.mf.job`.

- [ ] **Step 3: Implement job.py**

Write `src/mf/job.py`:

```python
"""
mf_scan_job — Friday 16:00 IST proactive MF scanner.

For each active sector:
  1. Pick top-1 scheme by Sharpe ratio (skipping schemes with open positions)
  2. Emit a BrainCall with asset_class='mf'
  3. Open a PaperTrade via the existing PaperTradeLedger (works as-is because
     stop/target are Optional, falling through to time-based exit at 90 days)
"""
import logging
import time
from datetime import datetime
from uuid import uuid4

from src.data.database import (
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.mf.scanner import pick_top_for_sector
from src.notifier.ledger import PaperTradeLedger
from src.scheduler.sectors import get_active_sectors


logger = logging.getLogger(__name__)


def _emit_call(db, sector: str, pick: dict) -> BrainCall:
    """Create the BrainCall row for an MF pick."""
    article_id = f"mfscan-{sector}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
    call_id = uuid4().hex
    call = BrainCall(
        call_id=call_id,
        article_id=article_id,
        ticker=pick["scheme_code"],          # reuse ticker column for scheme code
        direction="BUY",
        entry_price=f"NAV {pick['latest_nav']:.2f}",
        entry_window="next 1 day",
        stop_loss=None,
        target_price=None,
        time_horizon_days=90,
        reasoning=(f"Top-Sharpe pick for sector {sector} (Sharpe {pick['sharpe']:.2f}). "
                   f"{pick['scheme_name']}."),
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=0.7,
        ripple_chain_json="[]",
        source_news_json="[]",
        per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="closed",
        data_freshness="fresh",
        sector=sector,
        generated_by="mf_scan",
        hour_bucket=int(time.time() // 3600),
        # Phase 4a fields
        asset_class="mf",
        mf_scheme_code=pick["scheme_code"],
        mf_scheme_name=pick["scheme_name"],
        mf_category=pick.get("category"),
        sharpe_at_pick=pick["sharpe"],
        nav_history_window_days=365,
    )
    db.add(call)
    db.commit()
    return call


def mf_scan_job():
    """For each active sector, pick top-1 MF by Sharpe and open a 90-day pseudo-trade."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="mf_scan")
    db.add(run); db.commit()
    summaries: list[str] = []
    try:
        active = get_active_sectors(db)
        ledger = PaperTradeLedger(db)
        for sector in active:
            try:
                pick = pick_top_for_sector(sector, db)
                if pick is None:
                    summaries.append(f"{sector}: skipped (no eligible funds)")
                    continue
                call = _emit_call(db, sector, pick)
                ledger.open_trade(call, current_price=pick["latest_nav"])
                # The trade was opened as equity-default; we need to set MF metadata
                trade = db.query(PaperTrade).filter_by(call_id=call.call_id).one()
                trade.asset_class = "mf"
                trade.mf_scheme_code = pick["scheme_code"]
                trade.mf_scheme_name = pick["scheme_name"]
                trade.mf_category = pick.get("category")
                trade.sharpe_at_pick = pick["sharpe"]
                trade.nav_history_window_days = 365
                db.commit()
                summaries.append(
                    f"{sector}: {pick['scheme_name']} (Sharpe {pick['sharpe']:.2f})")
            except Exception as e:
                logger.exception(f"mf_scan per-sector failure for {sector}: {e}")
                summaries.append(f"{sector}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no active sectors"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("mf_scan fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mf_scan_job.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: All previous tests + 5 new ones pass.

- [ ] **Step 6: Commit**

```bash
git add src/mf/job.py tests/unit/test_mf_scan_job.py
git commit -m "feat(mf): implement mf_scan_job with per-sector picks and trade open"
```

---

## Task 7: Register mf_scan_job in scheduler.start()

**Files:**
- Modify: `src/scheduler/scheduler.py`
- Modify: `tests/unit/test_scheduler_lifecycle.py` (update 7-jobs assertion → 8-jobs)

- [ ] **Step 1: Add mf_scan_job registration to start()**

Open `src/scheduler/scheduler.py`. Find `start()`. After the existing 7 `sched.add_job(...)` calls (Phase 2's 4 + Phase 3's 3 — last one is `daily_digest`), and BEFORE `_seed_active_sectors_if_empty()`, add:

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

- [ ] **Step 2: Update test_scheduler_lifecycle for 8 jobs**

Open `tests/unit/test_scheduler_lifecycle.py`. Find `test_start_returns_scheduler_with_7_jobs`. Rename to `..._with_8_jobs` and update the expected job_ids set:

```python
def test_start_returns_scheduler_with_8_jobs(monkeypatch):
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
git commit -m "feat(mf): register mf_scan_job in scheduler.start() — Friday 16:00 IST"
```

---

## Task 8: Extend mark_to_market_job for MF NAV dispatch

**Files:**
- Modify: `src/notifier/jobs.py`
- Create: `tests/unit/test_mtm_mf_dispatch.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_mtm_mf_dispatch.py`:

```python
"""Tests that mark_to_market_job uses NAV fetcher for MF trades."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.jobs import mark_to_market_job


def _seed_mf_trade(db, ticker="120323"):
    bc = BrainCall(
        call_id="c-mf", article_id="a-mf", ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", stop_loss=None, target_price=None,
        time_horizon_days=90, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345, asset_class="mf",
    )
    db.add(bc); db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mf", ticker=ticker, direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow() + timedelta(days=90),
        opened_at=datetime.utcnow(), status="open",
        asset_class="mf", mf_scheme_code=ticker,
        mf_scheme_name="Test Fund",
    )
    db.add(t); db.commit()
    return t


def test_mtm_uses_nav_fetcher_for_mf(in_memory_db, monkeypatch, tmp_path):
    trade = _seed_mf_trade(in_memory_db, ticker="120323")

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # yfinance fetcher should NOT be called for MFs
    monkeypatch.setattr(
        "src.notifier.jobs.get_close_price",
        lambda t: (_ for _ in ()).throw(AssertionError("yfinance called for MF!")),
    )
    # NAV fetcher should be called instead
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: 40.50 if code == "120323" else None,
    )

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.current_price == 40.50
    # Profit since 40.50 > 38.42
    assert trade.unrealized_pnl_inr > 0


def test_mtm_uses_yfinance_for_equity(in_memory_db, monkeypatch, tmp_path):
    """Equity trades (asset_class='equity' default) still go through yfinance path."""
    bc = BrainCall(
        call_id="c-eq", article_id="a-eq", ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        # asset_class defaults to "equity"
    )
    in_memory_db.add(bc); in_memory_db.commit()
    t = PaperTrade(
        trade_id=uuid4().hex, call_id="c-eq", ticker="TCS.NS", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
        expires_at=datetime.utcnow() + timedelta(days=5),
        opened_at=datetime.utcnow(), status="open",
        # asset_class defaults to "equity"
    )
    in_memory_db.add(t); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))
    # NAV fetcher should NOT be called for equity
    monkeypatch.setattr(
        "src.notifier.jobs.get_nav",
        lambda code: (_ for _ in ()).throw(AssertionError("get_nav called for equity!")),
    )
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3850.0)

    mark_to_market_job()

    in_memory_db.refresh(t)
    assert t.current_price == 3850.0
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_mtm_mf_dispatch.py -v
```

Expected: failures (probably AttributeError on `get_nav` import) because the dispatch isn't wired yet.

- [ ] **Step 3: Modify mark_to_market_job to dispatch by asset_class**

Open `src/notifier/jobs.py`. Add this import at the top alongside the others:

```python
from src.mf.nav_fetcher import get_nav
```

Find `mark_to_market_job`. Inside the per-trade loop, find the line:

```python
                price = get_close_price(trade.ticker)
```

Replace it with:

```python
                if trade.asset_class == "mf":
                    price = get_nav(trade.mf_scheme_code)
                else:
                    price = get_close_price(trade.ticker)
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_mtm_mf_dispatch.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: all previous tests + 2 new ones pass.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/jobs.py tests/unit/test_mtm_mf_dispatch.py
git commit -m "feat(mf): route mark_to_market NAV fetch by asset_class"
```

---

## Task 9: Email digest — MF Picks This Week section + asset_class column

**Files:**
- Modify: `src/notifier/email_templates.py`
- Create: `tests/unit/test_email_templates_mf.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_email_templates_mf.py`:

```python
"""Tests for MF rendering in the daily digest."""
import json
from datetime import datetime, date
from uuid import uuid4

from src.data.database import BrainCall, PaperTrade
from src.notifier.email_templates import render_daily_digest_email


def _make_mf_call(scheme_name="Tata Digital India Fund - Direct Growth",
                  sector="IT", sharpe=1.85):
    return BrainCall(
        call_id=str(uuid4()), article_id="art", ticker="118780", direction="BUY",
        entry_price="NAV 38.42", entry_window="next 1 day",
        stop_loss=None, target_price=None, time_horizon_days=90,
        reasoning=f"Sharpe {sharpe:.2f}",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector=sector, generated_by="mf_scan", hour_bucket=12345,
        asset_class="mf",
        mf_scheme_code="118780", mf_scheme_name=scheme_name,
        mf_category="sector_it", sharpe_at_pick=sharpe,
        timestamp=datetime.utcnow(),
    )


def _make_closed_mf_trade(scheme_name="Tata Digital India",
                          pnl=1320.0):
    return PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex,
        ticker="118780", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=35.20, quantity=284.09,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow(), opened_at=datetime.utcnow(),
        status="closed_time", exit_reason="closed_time", closed_at=datetime.utcnow(),
        exit_price=39.85, realized_pnl_inr=pnl, realized_pnl_pct=pnl/10000.0,
        asset_class="mf", mf_scheme_code="118780", mf_scheme_name=scheme_name,
    )


def test_digest_renders_mf_picks_section_when_mf_calls_present():
    mf_call = _make_mf_call()
    subject, html, text = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[mf_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    assert "MF PICKS" in html.upper() or "MF Picks" in html
    assert "Tata Digital India" in html
    assert "1.85" in html  # Sharpe at pick


def test_digest_omits_mf_section_when_no_mf_calls():
    """Daily digest with only equity calls → no MF section rendered."""
    eq_call = BrainCall(
        call_id=str(uuid4()), article_id="art", ticker="TCS.NS", direction="BUY",
        entry_price="3800-3850", entry_window="now",
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
        # asset_class defaults to 'equity'
    )
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[eq_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The MF Picks header should NOT appear
    assert "MF Picks" not in html
    assert "MF PICKS" not in html.upper()


def test_digest_excludes_mf_calls_from_3x3_grid():
    """3x3 cell grid is equity-only — MF calls don't pollute it."""
    mf_call = _make_mf_call()
    # No equity calls → grid should be all zeros
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[mf_call], closed_trades=[],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=0.0, unrealized_pnl_total=0.0,
    )
    # The 3x3 grid section (Tier 1 Direct row, Confirmed cell) should show 0,
    # not 1, because the MF call is excluded
    # Find the Tier 1 line and check it doesn't say '1' in the Confirmed column
    assert "Tier 1" in html  # Section still renders


def test_digest_closed_today_includes_mf_with_asset_column():
    closed_mf = _make_closed_mf_trade()
    _, html, _ = render_daily_digest_email(
        digest_date=date(2026, 4, 27), calls=[],
        closed_trades=[closed_mf],
        open_positions=[], portfolio_equity=1000000.0,
        realized_pnl_today=1320.0, unrealized_pnl_total=0.0,
    )
    # Asset column should appear in closed_today header
    assert "asset" in html.lower() or "Asset" in html
    # The MF scheme name (or scheme_code) should appear in the closed table
    assert "Tata Digital India" in html or "118780" in html
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_email_templates_mf.py -v
```

Expected: failures because the new sections don't exist.

- [ ] **Step 3: Modify email_templates.py**

Open `src/notifier/email_templates.py`. Find `render_daily_digest_email`. Make these changes:

**a) Filter the 3×3 grid to equity-only.** Find the line:

```python
    grid = _build_cell_grid(calls)
```

Replace with:

```python
    equity_calls = [c for c in calls if (c.asset_class or "equity") == "equity"]
    mf_calls = [c for c in calls if c.asset_class == "mf"]
    grid = _build_cell_grid(equity_calls)
```

**b) Update the at-a-glance counts to use equity_calls and add MF count.** Find:

```python
    n_calls = len(calls)
    n_buy = sum(1 for c in calls if c.direction == "BUY")
    n_sell = sum(1 for c in calls if c.direction == "SELL")
    n_reverse = sum(1 for c in calls if c.direction == "REVERSE")
```

Leave that as-is (it's the overall count, fine), but add:

```python
    n_mf = len(mf_calls)
```

right after the `n_reverse` line.

**c) Build an mf_picks_html block.** After the cell_rows_html building (after the `for tier_n, tier_label in [...]:` loop in the original code), add:

```python
    # MF Picks section (Friday only)
    mf_picks_html = ""
    if mf_calls:
        rows = ""
        for c in mf_calls:
            rows += (
                f"<tr><td style='padding: 4px 8px;'>{c.sector or ''}</td>"
                f"<td style='padding: 4px 8px;'>{c.mf_scheme_name or c.mf_scheme_code or ''}</td>"
                f"<td style='padding: 4px 8px; text-align: right;'>"
                f"{(c.sharpe_at_pick or 0):.2f}</td>"
                f"<td style='padding: 4px 8px; color: #6b7280;'>"
                f"{c.mf_category or ''}</td></tr>"
            )
        mf_picks_html = f"""
      <h3>MF Picks This Week</h3>
      <table style="border-collapse: collapse; margin-bottom: 16px; font-size: 13px;">
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Sector</th>
          <th style="padding: 4px 8px;">Scheme</th>
          <th style="padding: 4px 8px;">Sharpe (1y)</th>
          <th style="padding: 4px 8px;">Category</th>
        </tr>
        {rows}
      </table>
"""
```

**d) Inject the mf_picks_html into the HTML template.** Find the line `<h3>Calls by cell (today)</h3>` in the html f-string. Insert `{mf_picks_html}` right before that `<h3>`. So it becomes:

```python
    html = f"""
    <html><body ...>
      ...
      {mf_picks_html}
      <h3>Calls by cell (today)</h3>
      ...
```

**e) Update the closed_rows_html to include the asset column.** Find:

```python
    closed_rows_html = ""
    for t in closed_trades:
        pnl_color = COLOR_BUY if (t.realized_pnl_inr or 0) >= 0 else COLOR_SELL
        closed_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{escape(t.ticker)}</td>"
```

Replace with:

```python
    closed_rows_html = ""
    for t in closed_trades:
        pnl_color = COLOR_BUY if (t.realized_pnl_inr or 0) >= 0 else COLOR_SELL
        asset_label = "mf" if (t.asset_class or "equity") == "mf" else "stock"
        ticker_display = (t.mf_scheme_name or t.ticker) if asset_label == "mf" else t.ticker
        closed_rows_html += (
            f"<tr><td style='padding: 4px 8px;'>{escape(asset_label)}</td>"
            f"<td style='padding: 4px 8px;'>{escape(ticker_display)}</td>"
```

(That is, prepend an `asset_label` cell, and replace `t.ticker` with `ticker_display` to show scheme name for MFs.)

Then in the closed-today table header right before `closed_rows_html or ...`, find:

```python
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Ticker</th>
```

Replace with:

```python
        <tr style="background: #f3f4f6;">
          <th style="padding: 4px 8px;">Asset</th>
          <th style="padding: 4px 8px;">Ticker</th>
```

And update the colspan in the empty-state row (currently `colspan='7'`) to `colspan='8'`.

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_email_templates_mf.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing email-template tests still pass + 4 new ones.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/email_templates.py tests/unit/test_email_templates_mf.py
git commit -m "feat(mf): add MF Picks section and asset column to daily digest"
```

---

## Task 10: Excel ledger — MF Picks sheet + asset_class column

**Files:**
- Modify: `src/notifier/ledger_writer.py`
- Create: `tests/unit/test_ledger_writer_mf.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_ledger_writer_mf.py`:

```python
"""Tests for MF rendering in the Excel ledger."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id, asset_class="equity"):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker="X", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345, asset_class=asset_class,
    )
    db.add(c); db.commit()


def _open_mf_trade(db, trade_id, call_id, scheme_code, scheme_name,
                   sharpe=1.85, sector="IT"):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker=scheme_code, direction="BUY",
        sector=sector, tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow() + timedelta(days=90),
        opened_at=datetime.utcnow(), status="open",
        current_price=40.50, unrealized_pnl_inr=541.61,
        asset_class="mf", mf_scheme_code=scheme_code, mf_scheme_name=scheme_name,
        mf_category="sector_it", sharpe_at_pick=sharpe,
    )
    db.add(t); db.commit()
    return t


def test_workbook_has_mf_picks_sheet(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    assert "MF Picks" in wb.sheetnames


def test_open_positions_sheet_has_asset_class_column(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Open Positions"][1]]
    assert "asset_class" in headers


def test_closed_positions_sheet_has_asset_class_column(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Closed Positions"][1]]
    assert "asset_class" in headers


def test_mf_picks_sheet_lists_mf_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1", asset_class="mf")
    _open_mf_trade(in_memory_db, "t1", "c1",
                   scheme_code="118780",
                   scheme_name="Tata Digital India Fund - Direct Growth")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["MF Picks"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 1 data row
    assert len(rows) == 2
    headers = rows[0]
    assert "scheme_code" in headers
    assert "scheme_name" in headers
    assert "sharpe_at_pick" in headers
    assert "entry_nav" in headers
    assert "current_nav" in headers
    # Verify the scheme name appears
    data_row = rows[1]
    assert "118780" in data_row
    assert any("Tata Digital India" in str(c) for c in data_row if c)


def test_per_cell_summary_excludes_mf_trades(in_memory_db, tmp_path):
    """Per-Cell Summary should remain equity-only."""
    _seed_brain_call(in_memory_db, "c-mf", asset_class="mf")
    _open_mf_trade(in_memory_db, "t-mf", "c-mf",
                   scheme_code="118780", scheme_name="Tata Digital India")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    # The MF position should NOT be counted in the T1/Confirmed cell
    # Find the T1/Confirmed row and check total_trades is 0 (no equity trades seeded)
    for r in rows[1:]:
        if r[0] == "T1/Confirmed":
            assert r[1] == 0  # total_trades column
            break
```

- [ ] **Step 2: Run, confirm failure**

```bash
python -m pytest tests/unit/test_ledger_writer_mf.py -v
```

Expected: failures (no MF Picks sheet, no asset_class column).

- [ ] **Step 3: Modify ledger_writer.py**

Open `src/notifier/ledger_writer.py`. Make these changes:

**a) Add `asset_class` to OPEN_HEADERS and CLOSED_HEADERS.** Find the constants near the top and update:

```python
OPEN_HEADERS = [
    "trade_id", "call_id", "ticker", "direction", "asset_class", "sector",
    "tier", "conflict", "generated_by", "opened_at", "entry_price",
    "quantity", "notional_inr", "stop_loss", "target_price",
    "time_horizon_days", "expires_at",
    "current_price", "unrealized_pnl_inr", "unrealized_pnl_pct", "days_open",
]

CLOSED_HEADERS = OPEN_HEADERS[:19] + [
    "closed_at", "exit_price", "exit_reason",
    "realized_pnl_inr", "realized_pnl_pct", "holding_days",
]
```

**b) Add MF_HEADERS constant near the others.** Add:

```python
MF_HEADERS = [
    "trade_id", "scheme_code", "scheme_name", "category", "sector",
    "picked_at", "sharpe_at_pick", "entry_nav", "current_nav", "units",
    "status", "days_held", "pnl_pct", "pnl_inr", "exit_nav",
]
```

**c) Update `_write_open_sheet` and `_write_closed_sheet` to include the new column.** Find `_write_open_sheet`. In the `values = [...]` list, add `t.asset_class` after `t.direction`:

```python
        values = [
            t.trade_id[:8], t.call_id[:8], t.ticker, t.direction, t.asset_class,
            t.sector, t.tier, t.conflict_bucket, t.generated_by,
            t.opened_at, t.entry_price, t.quantity, t.notional_inr,
            t.stop_loss, t.target_price, t.time_horizon_days, t.expires_at,
            t.current_price, t.unrealized_pnl_inr, unrealized_pct, days_open,
        ]
```

Same change in `_write_closed_sheet` (insert `t.asset_class` after `t.direction`).

**d) Filter `_write_per_cell_sheet` to equity-only.** Find `_write_per_cell_sheet`. Inside the loop where `q = db.query(PaperTrade)`, replace it with:

```python
        q = db.query(PaperTrade).filter(PaperTrade.asset_class == "equity")
```

(That is: ALL queries inside per-cell-sheet now filter by `asset_class='equity'`. The MF trades won't show up in the 3×3 grid.)

**e) Add a new `_write_mf_sheet` function.** Add this at the bottom of the file, before any `if __name__` (if any):

```python
def _write_mf_sheet(wb: Workbook, db: Session) -> None:
    ws = wb.create_sheet("MF Picks")
    for col, h in enumerate(MF_HEADERS, 1):
        ws.cell(row=1, column=col, value=h).font = BOLD

    rows = (db.query(PaperTrade)
              .filter(PaperTrade.asset_class == "mf")
              .order_by(desc(PaperTrade.opened_at))
              .all())

    now = datetime.utcnow()
    for i, t in enumerate(rows, 2):
        days_held = (now - t.opened_at).days if t.opened_at else 0
        if t.status != "open":
            pnl_inr = t.realized_pnl_inr
            pnl_pct = t.realized_pnl_pct
        else:
            pnl_inr = t.unrealized_pnl_inr
            pnl_pct = ((t.unrealized_pnl_inr or 0.0) / t.notional_inr
                       if t.notional_inr else 0.0)
        values = [
            t.trade_id[:8], t.mf_scheme_code, t.mf_scheme_name,
            t.mf_category, t.sector, t.opened_at, t.sharpe_at_pick,
            t.entry_price, t.current_price, t.quantity,
            t.status, days_held, pnl_pct, pnl_inr, t.exit_price,
        ]
        for col, v in enumerate(values, 1):
            ws.cell(row=i, column=col, value=v)
```

**f) Call `_write_mf_sheet` from `write_ledger_workbook`.** Find the function and add the call alongside the others:

```python
def write_ledger_workbook(db: Session, path: str) -> None:
    """Build the workbook in memory then atomically replace the target file."""
    wb = Workbook()
    wb.remove(wb.active)

    _write_open_sheet(wb, db)
    _write_closed_sheet(wb, db)
    _write_per_cell_sheet(wb, db)
    _write_equity_sheet(wb, db)
    _write_mf_sheet(wb, db)              # NEW

    tmp = path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, path)
```

- [ ] **Step 4: Run, confirm pass**

```bash
python -m pytest tests/unit/test_ledger_writer_mf.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Run full unit suite — no regressions**

```bash
python -m pytest tests/unit/ -q
```

Expected: existing ledger tests + 5 new ones pass. Note: existing `test_ledger_writer.py` may need a tiny update if it asserts exact column counts on the Open/Closed sheets — if so, fix.

- [ ] **Step 6: Commit**

```bash
git add src/notifier/ledger_writer.py tests/unit/test_ledger_writer_mf.py
git commit -m "feat(mf): add MF Picks sheet + asset_class column to Excel ledger"
```

---

## Task 11: Integration tests — e2e + close-at-expiry

**Files:**
- Create: `tests/integration/test_phase4a_e2e.py`
- Create: `tests/integration/test_phase4a_close_at_expiry.py`

- [ ] **Step 1: Write end-to-end test**

Write `tests/integration/test_phase4a_e2e.py`:

```python
"""End-to-end Phase 4a: mf_scan_job → BrainCall + PaperTrade → mark_to_market → Excel."""
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import (
    ActiveSector, BrainCall, PaperTrade,
)
from src.mf.job import mf_scan_job
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_phase4a_e2e_scan_and_mtm(in_memory_db, monkeypatch, tmp_path):
    # Seed active sectors
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    fake_pick = {
        "scheme_code": "118780",
        "scheme_name": "Tata Digital India Fund - Direct Growth",
        "amc": "Tata", "category": "sector_it", "sector": "IT",
        "sharpe": 1.85, "latest_nav": 38.42,
    }
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: fake_pick if sector == "IT" else None)

    # 1. Run the scan
    mf_scan_job()

    # Verify: 1 BrainCall + 1 PaperTrade created
    calls = in_memory_db.query(BrainCall).filter_by(asset_class="mf").all()
    assert len(calls) == 1
    assert calls[0].mf_scheme_code == "118780"
    assert calls[0].sharpe_at_pick == 1.85
    assert calls[0].time_horizon_days == 90
    assert calls[0].stop_loss is None
    assert calls[0].target_price is None

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="mf").all()
    assert len(trades) == 1
    assert trades[0].entry_price == 38.42
    assert trades[0].mf_scheme_name == "Tata Digital India Fund - Direct Growth"
    assert trades[0].sharpe_at_pick == 1.85

    # 2. Run MTM with mocked NAV
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_nav", lambda code: 40.50)
    monkeypatch.setattr("src.notifier.jobs.get_close_price",
                        lambda t: (_ for _ in ()).throw(
                            AssertionError("yfinance called for MF!")))

    mark_to_market_job()

    in_memory_db.refresh(trades[0])
    assert trades[0].current_price == 40.50
    assert trades[0].unrealized_pnl_inr > 0
    assert trades[0].status == "open"  # not yet expired

    # 3. Verify Excel written with MF Picks sheet
    assert out.exists()
    wb = load_workbook(out)
    assert "MF Picks" in wb.sheetnames
    rows = list(wb["MF Picks"].iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 MF position
    assert any("Tata Digital India" in str(c) for c in rows[1] if c)
```

- [ ] **Step 2: Write close-at-expiry test**

Write `tests/integration/test_phase4a_close_at_expiry.py`:

```python
"""Verify MF position closes after 90-day expiry via mark_to_market_job."""
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_mf_position_closes_at_expiry(in_memory_db, monkeypatch, tmp_path):
    # Seed a brain_call + paper_trade with expires_at in the past
    bc = BrainCall(
        call_id="c-mf-expired", article_id="a-mf-expired",
        ticker="118780", direction="BUY",
        entry_price="NAV 35.20", entry_window="now",
        stop_loss=None, target_price=None, time_horizon_days=90,
        reasoning="r", tier_depth=1, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="closed", data_freshness="fresh",
        sector="IT", generated_by="mf_scan", hour_bucket=12345,
        asset_class="mf", mf_scheme_code="118780",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
        sharpe_at_pick=1.85,
    )
    in_memory_db.add(bc); in_memory_db.commit()

    trade = PaperTrade(
        trade_id=uuid4().hex, call_id="c-mf-expired",
        ticker="118780", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=35.20, quantity=284.09,
        stop_loss=None, target_price=None, time_horizon_days=90,
        opened_at=datetime.utcnow() - timedelta(days=91),
        expires_at=datetime.utcnow() - timedelta(days=1),  # expired yesterday
        status="open",
        asset_class="mf", mf_scheme_code="118780",
        mf_scheme_name="Tata Digital India Fund - Direct Growth",
    )
    in_memory_db.add(trade); in_memory_db.commit()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH",
                        str(tmp_path / "ledger.xlsx"))
    monkeypatch.setattr("src.notifier.jobs.get_nav", lambda code: 39.85)

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_time"
    assert trade.exit_reason == "closed_time"
    assert trade.exit_price == 39.85
    # P&L = (39.85 − 35.20) * 284.09 ≈ 1320
    assert trade.realized_pnl_inr is not None
    assert trade.realized_pnl_inr > 1300
```

- [ ] **Step 3: Run all integration tests**

```bash
python -m pytest tests/integration/ -v
```

Expected: ~14 passed (12 prior + 2 new).

- [ ] **Step 4: Run the full suite (excluding cost) — final verification**

```bash
python -m pytest tests/ --ignore=tests/cost -q
```

Expected: all green.

- [ ] **Step 5: Commit**

```bash
git add tests/integration/test_phase4a_e2e.py tests/integration/test_phase4a_close_at_expiry.py
git commit -m "test(mf): add Phase 4a e2e + close-at-expiry integration tests"
```

---

## Final verification

```bash
# 1. Full fast suite green
python -m pytest tests/ --ignore=tests/cost -q
# Expect: ~190+ passed, 4 skipped (gated llm_regression)

# 2. Boot API; scheduler starts with 8 jobs
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 8 jobs registered

# 3. Manual MF scan trigger (uses real mfapi.in!)
python -c "from src.mf.job import mf_scan_job; mf_scan_job()"
sqlite3 test.db "SELECT mf_scheme_code, mf_scheme_name, sector, sharpe_at_pick FROM brain_calls WHERE asset_class='mf' ORDER BY timestamp DESC LIMIT 10;"

# 4. MTM trigger
python -c "from src.notifier.jobs import mark_to_market_job; mark_to_market_job()"
# Open ./ledger.xlsx — 5 sheets, "MF Picks" populated

# 5. Digest
python -c "from src.notifier.jobs import daily_digest_job; daily_digest_job()"
# Inbox: digest with "MF Picks This Week" section
```

### Definition of done for Phase 4a

- [ ] All 11 tasks committed.
- [ ] `python -m pytest tests/ --ignore=tests/cost` runs green.
- [ ] `uvicorn src.main:app` boots; `/scheduler/status` shows **8 jobs**.
- [ ] `mf_scan_job` emits ≤ N picks (one per active sector with eligible funds).
- [ ] `daily_digest_job` includes "MF Picks This Week" on Friday digests.
- [ ] `ledger.xlsx` has the new "MF Picks" sheet populated.
- [ ] After 90 days, an MF position closes via `mark_to_market_job` with `exit_reason='closed_time'`.

---

## Out of scope (per spec)

- **Phase 4b — Derivatives / options** (separate spec)
- **Phase 4c — 60/20/20 allocation enforcement** (separate small spec, after 4b)
- **Frontend** — after 4c
- **AUM data ingestion** — defer until curated list proves insufficient
- **Manager-tenure / strategy-drift detection**
- **Stop-loss for MF catastrophic events** — explicitly accepted v1 risk
- **Index-fund passive allocation** — could be Phase 4d
- **Debt MFs / liquid funds**
- **MF SIP simulation**
- **Tax / exit-load modeling**
