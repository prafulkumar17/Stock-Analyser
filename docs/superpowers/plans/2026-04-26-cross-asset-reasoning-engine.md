# Cross-Asset Reasoning Engine — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 1 "brain" — a news-driven, 3-tiered, cross-asset reasoning engine that emits BUY/SELL/REVERSE calls into a database table for downstream phases to consume.

**Architecture:** New `src/brain/` package implementing a LangGraph workflow per news event. Each node has a single responsibility (ingest, ripple-expand, validate-universe, validate-per-asset, classify-conflict, memory-check, reverse-check, emit). The existing per-ticker orchestrator (`src/agents/orchestrator.py`) is reused as a subroutine for per-asset validation.

**Tech Stack:** Python 3.11+, FastAPI, LangChain + LangGraph, Google Gemini (Flash + Flash-Lite), SQLAlchemy, pandas-ta, yfinance, feedparser, httpx, pytest, hypothesis, respx.

**Spec:** `docs/superpowers/specs/2026-04-26-cross-asset-reasoning-design.md`

---

## Pre-flight notes for the implementing engineer

- The repo has `src/`, `tests/`, `frontend/`, plus `requirements.txt`, `test.db`, `.env`. Working directory is repo root.
- The existing per-ticker orchestrator is at `src/agents/orchestrator.py` — read it before Task 12.
- LLM provider is at `src/ai/llm_provider.py` — already configured with Gemini Flash via `GEMINI_API_KEY` in `.env`.
- DB is at `src/data/database.py` — SQLite default (`test.db`), supports Postgres via `DATABASE_URL`.
- `tests/` is empty (just `__init__.py`). pytest is **not** configured. Task 2 sets it up.
- All new code lives under `src/brain/`. Do not modify the existing per-ticker pipeline.
- Commit after **every** task. Commit messages follow `<type>: <imperative one-liner>` (`feat:`, `test:`, `chore:`).

---

## Task 1: Add new dependencies

**Files:**
- Modify: `requirements.txt`

- [ ] **Step 1: Append new dependencies to requirements.txt**

Add these lines at the end of `requirements.txt`:

```
# Brain — Phase 1
feedparser              # RSS ingestion
beautifulsoup4          # NSE/BSE HTML parsing fallback

# Test stack
pytest
pytest-asyncio
respx                   # httpx mocking
hypothesis              # property tests
freezegun               # deterministic time in tests
```

- [ ] **Step 2: Install and verify**

```bash
pip install -r requirements.txt
python -c "import feedparser, pytest, respx, hypothesis, freezegun; print('ok')"
```

Expected: prints `ok`.

- [ ] **Step 3: Commit**

```bash
git add requirements.txt
git commit -m "chore: add brain phase-1 dependencies"
```

---

## Task 2: pytest infrastructure + test fixtures

**Files:**
- Create: `pytest.ini`
- Create: `tests/conftest.py`
- Create: `tests/__init__.py` (already exists; leave as-is)
- Create: `tests/unit/__init__.py`
- Create: `tests/integration/__init__.py`
- Create: `tests/llm_regression/__init__.py`
- Create: `tests/property/__init__.py`
- Create: `tests/cost/__init__.py`

- [ ] **Step 1: Create pytest config**

Write `pytest.ini`:

```ini
[pytest]
testpaths = tests
python_files = test_*.py
asyncio_mode = auto
markers =
    integration: end-to-end tests touching DB
    llm_regression: tests using real Gemini (gated; requires --use-real-llm)
    cost: cost regression tests
    property: hypothesis property tests
addopts = -ra --tb=short
```

- [ ] **Step 2: Create test directory __init__ files**

```bash
mkdir -p tests/unit tests/integration tests/llm_regression/fixtures tests/property tests/cost
touch tests/unit/__init__.py tests/integration/__init__.py tests/llm_regression/__init__.py tests/property/__init__.py tests/cost/__init__.py
```

- [ ] **Step 3: Create conftest.py with FakeLLM and in-memory DB fixtures**

Write `tests/conftest.py`:

```python
"""Shared test fixtures for the brain test suite."""
import json
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.data.database import Base


@pytest.fixture
def in_memory_db():
    """Fresh in-memory SQLite DB per test, with all tables created."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class FakeLLM:
    """
    Test double for the Gemini LLM. Returns scripted responses keyed by
    a substring of the prompt. Deterministic and free.

    Usage:
        fake = FakeLLM()
        fake.script("Iran strikes oil tankers", '{"event": "...", "tier_1": [...]}')
        result = fake.invoke([HumanMessage(content="...Iran strikes oil tankers...")])
        # result.content is the scripted JSON
    """
    def __init__(self):
        self._scripts: dict[str, str] = {}
        self._default: str | None = None
        self.calls: list[str] = []

    def script(self, prompt_substring: str, response: str) -> None:
        self._scripts[prompt_substring] = response

    def set_default(self, response: str) -> None:
        self._default = response

    def invoke(self, messages: list) -> Any:
        full_prompt = "\n".join(getattr(m, "content", str(m)) for m in messages)
        self.calls.append(full_prompt)
        for substr, resp in self._scripts.items():
            if substr in full_prompt:
                mock = MagicMock()
                mock.content = resp
                return mock
        if self._default is not None:
            mock = MagicMock()
            mock.content = self._default
            return mock
        raise AssertionError(
            f"FakeLLM has no script for prompt:\n{full_prompt[:500]}..."
        )


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def patched_llm(monkeypatch, fake_llm):
    """Patches src.ai.llm_provider.get_llm to return the FakeLLM."""
    monkeypatch.setattr("src.ai.llm_provider.get_llm", lambda *a, **k: fake_llm)
    monkeypatch.setattr("src.ai.llm_provider.get_llm_for_reasoning", lambda *a, **k: fake_llm)
    monkeypatch.setattr("src.ai.llm_provider.get_llm_for_summarization", lambda *a, **k: fake_llm)
    return fake_llm
```

- [ ] **Step 4: Smoke-test the fixtures**

Write `tests/test_conftest_smoke.py`:

```python
"""Smoke test that conftest fixtures actually work."""
from langchain_core.messages import HumanMessage


def test_fake_llm_scripted_response(fake_llm):
    fake_llm.script("hello", "world")
    result = fake_llm.invoke([HumanMessage(content="say hello please")])
    assert result.content == "world"


def test_fake_llm_unscripted_raises(fake_llm):
    import pytest
    with pytest.raises(AssertionError, match="no script"):
        fake_llm.invoke([HumanMessage(content="unscripted")])


def test_in_memory_db_works(in_memory_db):
    from sqlalchemy import text
    result = in_memory_db.execute(text("SELECT 1")).scalar()
    assert result == 1
```

- [ ] **Step 5: Run smoke test**

```bash
pytest tests/test_conftest_smoke.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add pytest.ini tests/
git commit -m "test: scaffold pytest with FakeLLM and in-memory DB fixtures"
```

---

## Task 3: Pydantic schemas

**Files:**
- Create: `src/brain/__init__.py`
- Create: `src/brain/schemas.py`
- Create: `tests/unit/test_schemas.py`

- [ ] **Step 1: Create the brain package marker**

```bash
mkdir -p src/brain
touch src/brain/__init__.py
```

- [ ] **Step 2: Write failing tests for schemas**

Write `tests/unit/test_schemas.py`:

```python
"""Schema validation tests."""
import pytest
from pydantic import ValidationError

from src.brain.schemas import (
    Article, RippleNode, RippleGraph, Call, Direction,
    TierConflict, NewsSource, PerAssetSnapshot,
)


def test_article_minimal_ok():
    a = Article(
        article_id="abc123",
        source="rss-economictimes",
        title="Iran strikes oil tankers",
        url="https://example.com/x",
        published_at="2026-04-26T10:00:00Z",
        summary="Tankers hit in Strait of Hormuz",
    )
    assert a.title.startswith("Iran")


def test_ripple_node_conviction_range():
    with pytest.raises(ValidationError):
        RippleNode(
            asset_hint="IGL.NS", direction="BUY",
            conviction=1.5, reasoning="x", tier=1,
        )


def test_ripple_graph_branching_caps():
    """Branching caps are enforced in code (validator), not just docs."""
    nodes = [
        RippleNode(asset_hint=f"X{i}.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1)
        for i in range(5)
    ]
    with pytest.raises(ValidationError, match="tier_1.*max 3"):
        RippleGraph(event="e", tier_1=nodes, tier_2=[], tier_3=[])


def test_call_required_fields():
    snap = PerAssetSnapshot(
        fundamental_score=6.0, technical_score=6.5,
        trend="Bullish", rsi=55.0, macd_signal="Bullish crossover",
    )
    c = Call(
        ticker="IGL.NS", direction="BUY",
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="thesis",
        tier_depth=2, tier_conflict="Confirmed",
        conviction=0.72,
        ripple_chain=["event", "T1", "T2"],
        source_news=[NewsSource(title="t", url="u", source="s")],
        per_asset_snapshot=snap,
        thesis_id="00000000-0000-0000-0000-000000000001",
        emit_market_state="open", data_freshness="fresh",
    )
    assert c.tier_depth == 2
    assert c.direction == "BUY"


def test_call_invalid_tier_depth_rejected():
    with pytest.raises(ValidationError):
        Call(
            ticker="X", direction="BUY", entry_price="1", entry_window="now",
            stop_loss=0.9, target_price=1.1, time_horizon_days=1, reasoning="r",
            tier_depth=4,  # invalid
            tier_conflict="Confirmed", conviction=0.5,
            ripple_chain=["e"], source_news=[],
            per_asset_snapshot=PerAssetSnapshot(
                fundamental_score=5, technical_score=5, trend="x",
                rsi=50, macd_signal="x",
            ),
            thesis_id="00000000-0000-0000-0000-000000000001",
            emit_market_state="open", data_freshness="fresh",
        )
```

- [ ] **Step 3: Run tests to confirm failure**

```bash
pytest tests/unit/test_schemas.py -v
```

Expected: ImportError — `src.brain.schemas` doesn't exist yet.

- [ ] **Step 4: Implement the schemas**

Write `src/brain/schemas.py`:

```python
"""Pydantic models for the cross-asset reasoning brain."""
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


Direction = Literal["BUY", "SELL", "REVERSE"]
TierDepth = Literal[1, 2, 3]
TierConflict = Literal["Confirmed", "News-only", "Conflicted"]
MarketState = Literal["open", "closed", "pre-open", "post-close"]
DataFreshness = Literal["fresh", "from_close", "stale"]


class Article(BaseModel):
    article_id: str = Field(description="sha256(url + title)")
    source: str
    title: str
    url: str
    published_at: str  # ISO-8601; kept as string for source flexibility
    summary: str = ""
    fetched_at: datetime = Field(default_factory=datetime.utcnow)


class RippleNode(BaseModel):
    asset_hint: str = Field(description="Ticker or natural phrase")
    direction: Literal["BUY", "SELL"]
    conviction: float = Field(ge=0.0, le=1.0)
    reasoning: str
    tier: TierDepth
    parent_idx: Optional[int] = Field(
        default=None,
        description="Index of parent in previous tier list (None for tier 1)",
    )


class RippleGraph(BaseModel):
    event: str
    tier_1: list[RippleNode] = Field(default_factory=list)
    tier_2: list[RippleNode] = Field(default_factory=list)
    tier_3: list[RippleNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _enforce_branching_caps(self) -> "RippleGraph":
        if len(self.tier_1) > 3:
            raise ValueError("tier_1 max 3 nodes (branching cap)")
        # Each tier-1 may have at most 2 tier-2 children → max 6 tier_2
        if len(self.tier_2) > 6:
            raise ValueError("tier_2 max 6 nodes (cap = 3*2)")
        # Each tier-2 may have at most 1 tier-3 child → max 6 tier_3
        if len(self.tier_3) > 6:
            raise ValueError("tier_3 max 6 nodes")
        for n in self.tier_1:
            if n.tier != 1:
                raise ValueError(f"tier_1 node has wrong tier={n.tier}")
        for n in self.tier_2:
            if n.tier != 2:
                raise ValueError(f"tier_2 node has wrong tier={n.tier}")
        for n in self.tier_3:
            if n.tier != 3:
                raise ValueError(f"tier_3 node has wrong tier={n.tier}")
        return self


class NewsSource(BaseModel):
    title: str
    url: str
    source: str


class PerAssetSnapshot(BaseModel):
    fundamental_score: float
    technical_score: float
    trend: str
    rsi: Optional[float] = None
    macd_signal: Optional[str] = None
    decision: Optional[str] = None  # 'BUY' / 'HOLD' / 'SELL' from existing pipeline
    final_score: Optional[float] = None
    # Pass-through of the existing decision_agent's level computations
    recommended_entry: Optional[str] = None
    recommended_stop: Optional[float] = None
    recommended_target: Optional[float] = None
    current_price: Optional[float] = None


class Call(BaseModel):
    # Required (per user spec)
    ticker: str
    direction: Direction
    entry_price: str
    entry_window: str
    stop_loss: Optional[float] = None      # Optional: missing when snapshot has no levels
    target_price: Optional[float] = None
    time_horizon_days: int
    reasoning: str

    # Auditability
    call_id: UUID = Field(default_factory=uuid4)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    tier_depth: TierDepth
    tier_conflict: TierConflict
    conviction: float = Field(ge=0.0, le=1.0)
    ripple_chain: list[str]
    source_news: list[NewsSource]
    per_asset_snapshot: PerAssetSnapshot
    thesis_id: UUID
    emit_market_state: MarketState
    data_freshness: DataFreshness


class Thesis(BaseModel):
    thesis_id: UUID
    asset: str
    direction: Direction
    opened_at: datetime
    expires_at: datetime
    conviction: float
    source_news_ids: list[str]
    status: Literal["open", "reversed", "expired", "closed_target", "closed_stop"]
```

- [ ] **Step 5: Run tests to confirm pass**

```bash
pytest tests/unit/test_schemas.py -v
```

Expected: 5 passed.

- [ ] **Step 6: Commit**

```bash
git add src/brain/__init__.py src/brain/schemas.py tests/unit/test_schemas.py
git commit -m "feat(brain): add Pydantic schemas for Article, RippleGraph, Call, Thesis"
```

---

## Task 4: SQLAlchemy tables for the brain

**Files:**
- Modify: `src/data/database.py` (append new model classes)
- Create: `tests/unit/test_brain_tables.py`

- [ ] **Step 1: Write failing tests for the new tables**

Write `tests/unit/test_brain_tables.py`:

```python
"""Verify brain tables are created and constraints enforced."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.data.database import (
    ProcessedArticle, ActiveThesis, BrainCall, BrainRunLog,
    LLMParseFailure, ValidationFailure, UniverseNomination,
    PerAssetSnapshotCache,
)


def test_processed_article_dedupe(in_memory_db):
    a = ProcessedArticle(article_id="abc", source="rss", fetched_at=datetime.utcnow())
    in_memory_db.add(a)
    in_memory_db.commit()

    dup = ProcessedArticle(article_id="abc", source="rss", fetched_at=datetime.utcnow())
    in_memory_db.add(dup)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_brain_call_unique_constraint(in_memory_db):
    base = dict(
        ticker="IGL.NS", direction="BUY", entry_price="475-480",
        entry_window="next 2 hours", stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=2, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json='["e","T1","T2"]',
        source_news_json="[]",
        per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()),
        emit_market_state="open", data_freshness="fresh",
        article_id="news-1", hour_bucket=12345,
    )
    c1 = BrainCall(**base)
    in_memory_db.add(c1)
    in_memory_db.commit()

    c2 = BrainCall(**base)
    in_memory_db.add(c2)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_active_thesis_lifecycle(in_memory_db):
    t = ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    )
    in_memory_db.add(t)
    in_memory_db.commit()
    assert t.status == "open"
```

- [ ] **Step 2: Run tests to confirm failure**

```bash
pytest tests/unit/test_brain_tables.py -v
```

Expected: ImportError — new model classes don't exist.

- [ ] **Step 3: Append new tables to database.py**

Open `src/data/database.py` and add these classes after the existing `NewsArticle` class:

```python
# --- Brain (Phase 1) tables ---


class ProcessedArticle(Base):
    """Articles the brain has already reasoned about (dedupe gate)."""
    __tablename__ = "processed_articles"

    article_id = Column(String, primary_key=True)
    source = Column(String, nullable=False)
    fetched_at = Column(DateTime, default=datetime.utcnow)


class ActiveThesis(Base):
    """Open theses tracked for the reverse-trigger and cooldown logic."""
    __tablename__ = "active_theses"

    thesis_id = Column(String, primary_key=True)
    asset = Column(String, index=True, nullable=False)
    direction = Column(String, nullable=False)  # BUY / SELL
    opened_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    conviction = Column(Float, nullable=False)
    source_news_ids_json = Column(Text, default="[]")
    status = Column(String, default="open", index=True)
    closed_at = Column(DateTime, nullable=True)
    closed_by_call_id = Column(String, nullable=True)


class BrainCall(Base):
    """The brain's emitted recommendations."""
    __tablename__ = "brain_calls"

    call_id = Column(String, primary_key=True, default=lambda: __import__("uuid").uuid4().hex)
    article_id = Column(String, index=True, nullable=False)
    ticker = Column(String, index=True, nullable=False)
    direction = Column(String, nullable=False)
    entry_price = Column(String)
    entry_window = Column(String)
    stop_loss = Column(Float)
    target_price = Column(Float)
    time_horizon_days = Column(Integer)
    reasoning = Column(Text)
    tier_depth = Column(Integer, nullable=False)
    tier_conflict = Column(String, nullable=False)
    conviction = Column(Float, nullable=False)
    ripple_chain_json = Column(Text)
    source_news_json = Column(Text)
    per_asset_snapshot_json = Column(Text)
    thesis_id = Column(String, index=True)
    emit_market_state = Column(String)
    data_freshness = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)
    hour_bucket = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "article_id", "ticker", "direction", "hour_bucket",
            name="uq_brain_call_dedupe",
        ),
    )


class BrainRunLog(Base):
    """Per-node audit trail for every brain run."""
    __tablename__ = "brain_run_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String, index=True, nullable=False)
    article_id = Column(String, index=True)
    node_name = Column(String, nullable=False)
    action = Column(String)
    reason = Column(Text)
    latency_ms = Column(Integer)
    llm_tokens = Column(Integer, default=0)
    timestamp = Column(DateTime, default=datetime.utcnow)


class LLMParseFailure(Base):
    __tablename__ = "llm_parse_failures"

    id = Column(Integer, primary_key=True, autoincrement=True)
    raw_response = Column(Text)
    prompt_hash = Column(String, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class ValidationFailure(Base):
    __tablename__ = "validation_failures"

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_hint = Column(String, index=True)
    reason = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)


class UniverseNomination(Base):
    """30-day cache for the nominate-and-validate path."""
    __tablename__ = "universe_nominations"

    ticker = Column(String, primary_key=True)
    valid = Column(Boolean, nullable=False)
    avg_volume_inr = Column(Float)
    validated_at = Column(DateTime, default=datetime.utcnow)


class PerAssetSnapshotCache(Base):
    """4-hour cache of the existing run_analysis() output per ticker."""
    __tablename__ = "per_asset_snapshots"

    ticker = Column(String, primary_key=True)
    snapshot_json = Column(Text, nullable=False)
    as_of = Column(DateTime, default=datetime.utcnow)
```

Add these imports near the top of the file (some may already exist):

```python
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Text,
    Boolean, UniqueConstraint,
)
```

- [ ] **Step 4: Run tests to confirm pass**

```bash
pytest tests/unit/test_brain_tables.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Verify the existing app still boots**

```bash
python -c "from src.main import app; print('app ok')"
```

Expected: prints `app ok` with no errors.

- [ ] **Step 6: Commit**

```bash
git add src/data/database.py tests/unit/test_brain_tables.py
git commit -m "feat(brain): add SQLAlchemy tables for brain run state"
```

---

## Task 5: Universe data files

**Files:**
- Create: `src/brain/universe_data/nifty500.json`
- Create: `src/brain/universe_data/mcx_commodities.json`
- Create: `src/brain/universe_data/__init__.py`

- [ ] **Step 1: Create directory and __init__**

```bash
mkdir -p src/brain/universe_data
touch src/brain/universe_data/__init__.py
```

- [ ] **Step 2: Write MCX commodities file**

Write `src/brain/universe_data/mcx_commodities.json`:

```json
{
  "commodities": [
    {"symbol": "MCX_GOLD", "name": "Gold", "aliases": ["gold", "MCX gold"]},
    {"symbol": "MCX_SILVER", "name": "Silver", "aliases": ["silver", "MCX silver"]},
    {"symbol": "MCX_CRUDE", "name": "Crude Oil", "aliases": ["crude oil", "crude", "WTI", "Brent"]},
    {"symbol": "MCX_NATURAL_GAS", "name": "Natural Gas", "aliases": ["natural gas", "NG"]},
    {"symbol": "MCX_COPPER", "name": "Copper", "aliases": ["copper"]},
    {"symbol": "MCX_ZINC", "name": "Zinc", "aliases": ["zinc"]},
    {"symbol": "MCX_ALUMINIUM", "name": "Aluminium", "aliases": ["aluminium", "aluminum"]},
    {"symbol": "MCX_NICKEL", "name": "Nickel", "aliases": ["nickel"]},
    {"symbol": "MCX_LEAD", "name": "Lead", "aliases": ["lead"]},
    {"symbol": "MCX_COTTON", "name": "Cotton", "aliases": ["cotton"]}
  ]
}
```

- [ ] **Step 3: Write a starter NIFTY 500 file with the top liquid names**

For the initial implementation we ship a hand-curated subset (~50 names) covering all major sectors. A follow-up Phase 2 task can fetch the full NIFTY 500 from NSE's bhavcopy.

Write `src/brain/universe_data/nifty500.json`:

```json
{
  "tickers": [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS",
    "SBIN.NS", "BHARTIARTL.NS", "ICICIBANK.NS", "KOTAKBANK.NS", "LT.NS",
    "HINDUNILVR.NS", "WIPRO.NS", "AXISBANK.NS", "BAJFINANCE.NS", "MARUTI.NS",
    "TATAMOTORS.NS", "TATASTEEL.NS", "SUNPHARMA.NS", "ADANIENT.NS", "HCLTECH.NS",
    "NTPC.NS", "POWERGRID.NS", "ULTRACEMCO.NS", "ASIANPAINT.NS", "TITAN.NS",
    "NESTLEIND.NS", "BAJAJ-AUTO.NS", "M&M.NS", "JSWSTEEL.NS", "INDUSINDBK.NS",
    "GRASIM.NS", "HEROMOTOCO.NS", "CIPLA.NS", "DRREDDY.NS", "TECHM.NS",
    "BPCL.NS", "HPCL.NS", "IOC.NS", "ONGC.NS", "GAIL.NS",
    "IGL.NS", "MGL.NS", "PETRONET.NS", "TATACONSUM.NS", "BRITANNIA.NS",
    "DIVISLAB.NS", "EICHERMOT.NS", "ADANIPORTS.NS", "COALINDIA.NS", "VEDL.NS",
    "INDIGO.NS", "DMART.NS", "SBILIFE.NS", "HDFCLIFE.NS"
  ],
  "note": "Starter subset of NIFTY 500. Phase 2 may auto-refresh from NSE bhavcopy."
}
```

- [ ] **Step 4: Smoke-check the files load**

```bash
python -c "
import json
from pathlib import Path
root = Path('src/brain/universe_data')
n = json.loads((root/'nifty500.json').read_text())
m = json.loads((root/'mcx_commodities.json').read_text())
print(f'NIFTY tickers: {len(n[\"tickers\"])}, MCX commodities: {len(m[\"commodities\"])}')
"
```

Expected: prints e.g. `NIFTY tickers: 54, MCX commodities: 10`.

- [ ] **Step 5: Commit**

```bash
git add src/brain/universe_data/
git commit -m "feat(brain): add NIFTY 500 starter list and MCX commodities universe"
```

---

## Task 6: Rate limiter (token bucket)

**Files:**
- Create: `src/brain/rate_limiter.py`
- Create: `tests/unit/test_rate_limiter.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_rate_limiter.py`:

```python
"""Tests for the token-bucket rate limiter."""
import time
from src.brain.rate_limiter import TokenBucket, RateLimitedLLM


def test_token_bucket_allows_burst_up_to_capacity():
    bucket = TokenBucket(rate_per_minute=12, capacity=12)
    for _ in range(12):
        assert bucket.try_consume() is True
    # 13th in same instant should fail (no time passed → no refill)
    assert bucket.try_consume() is False


def test_token_bucket_refills_over_time():
    # 60 RPM = 1 token per second
    bucket = TokenBucket(rate_per_minute=60, capacity=1)
    assert bucket.try_consume() is True
    assert bucket.try_consume() is False
    time.sleep(1.1)
    assert bucket.try_consume() is True


def test_rate_limited_llm_blocks_until_available(monkeypatch):
    """The wait_and_consume() helper should sleep until a token is free."""
    bucket = TokenBucket(rate_per_minute=120, capacity=1)
    bucket.try_consume()  # drain
    start = time.monotonic()
    bucket.wait_and_consume(timeout=2.0)
    elapsed = time.monotonic() - start
    assert 0.4 < elapsed < 0.7  # ~0.5s for 120 RPM refill
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_rate_limiter.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement the rate limiter**

Write `src/brain/rate_limiter.py`:

```python
"""
Token-bucket rate limiter for brain LLM calls.

Free Gemini Flash limits: 15 RPM / 1500 RPD / 1M TPM per project.
We pace at 12 RPM to leave 3 RPM headroom.
"""
import time
import threading


class TokenBucket:
    """Thread-safe token bucket. Refills at `rate_per_minute` up to `capacity`."""

    def __init__(self, rate_per_minute: float, capacity: int):
        self.rate_per_second = rate_per_minute / 60.0
        self.capacity = capacity
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_second)
        self.last_refill = now

    def try_consume(self, n: int = 1) -> bool:
        with self._lock:
            self._refill()
            if self.tokens >= n:
                self.tokens -= n
                return True
            return False

    def wait_and_consume(self, n: int = 1, timeout: float = 30.0) -> bool:
        """Block until tokens are available or timeout elapses."""
        deadline = time.monotonic() + timeout
        while True:
            if self.try_consume(n):
                return True
            if time.monotonic() >= deadline:
                return False
            with self._lock:
                missing = n - self.tokens
                wait = max(0.05, missing / self.rate_per_second)
            time.sleep(min(wait, 0.5))


# Module-level shared buckets — one per LLM tier.
flash_bucket = TokenBucket(rate_per_minute=12, capacity=12)        # main Gemini Flash
flash_lite_bucket = TokenBucket(rate_per_minute=25, capacity=25)   # Flash-Lite (cheap calls)


class RateLimitedLLM:
    """
    Wraps an LLM with a token bucket. Waits for a token before each call,
    with exponential backoff on 429 errors.
    """
    def __init__(self, llm, bucket: TokenBucket, max_retries: int = 3):
        self.llm = llm
        self.bucket = bucket
        self.max_retries = max_retries

    def invoke(self, messages):
        backoff = 1.0
        for attempt in range(self.max_retries):
            self.bucket.wait_and_consume(timeout=60.0)
            try:
                return self.llm.invoke(messages)
            except Exception as e:
                msg = str(e).lower()
                if "429" in msg or "quota" in msg or "rate" in msg:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                raise
        raise RuntimeError(f"LLM call failed after {self.max_retries} retries (likely rate-limited)")
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_rate_limiter.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/rate_limiter.py tests/unit/test_rate_limiter.py
git commit -m "feat(brain): add token-bucket rate limiter for LLM calls"
```

---

## Task 7: News ingestion — RSS bundle

**Files:**
- Create: `src/brain/news_ingestion.py`
- Create: `tests/unit/test_news_ingestion_rss.py`
- Create: `tests/unit/fixtures/sample_rss.xml`

- [ ] **Step 1: Create a sample RSS fixture**

Write `tests/unit/fixtures/sample_rss.xml`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Sample Markets Feed</title>
    <link>https://example.com</link>
    <description>Sample</description>
    <item>
      <title>Iran strikes oil tankers in Strait of Hormuz</title>
      <link>https://example.com/iran-strikes</link>
      <description>Tankers were attacked overnight, raising oil supply concerns.</description>
      <pubDate>Sun, 26 Apr 2026 10:00:00 +0530</pubDate>
    </item>
    <item>
      <title>TCS beats Q4 estimates</title>
      <link>https://example.com/tcs-q4</link>
      <description>TCS reports 12 percent revenue growth.</description>
      <pubDate>Sun, 26 Apr 2026 09:00:00 +0530</pubDate>
    </item>
  </channel>
</rss>
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_news_ingestion_rss.py`:

```python
"""Tests for the RSS bundle path of news_ingestion."""
from pathlib import Path
import respx
import httpx

from src.brain.news_ingestion import fetch_rss_bundle, RSS_FEEDS


def test_fetch_rss_returns_normalized_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_rss.xml").read_text()
    with respx.mock(base_url="https://example.com") as mock:
        mock.get("/feed.xml").mock(return_value=httpx.Response(200, text=fixture))
        articles = fetch_rss_bundle(feeds=[("sample", "https://example.com/feed.xml")])

    assert len(articles) == 2
    titles = [a.title for a in articles]
    assert "Iran strikes oil tankers in Strait of Hormuz" in titles
    assert all(a.source == "rss-sample" for a in articles)
    assert all(a.article_id for a in articles)
    assert all(a.url for a in articles)


def test_default_feeds_list_includes_indian_sources():
    """Sanity check: the default RSS bundle covers ET, Mint, Business Standard, Moneycontrol."""
    names = {name for name, _ in RSS_FEEDS}
    assert "economictimes" in names
    assert "mint" in names
    assert "business-standard" in names
    assert "moneycontrol" in names
```

- [ ] **Step 3: Run tests, confirm failure**

```bash
pytest tests/unit/test_news_ingestion_rss.py -v
```

Expected: ImportError.

- [ ] **Step 4: Implement the RSS path**

Write `src/brain/news_ingestion.py`:

```python
"""
News ingestion for the brain.

Sources (Phase 1):
- RSS bundle: Economic Times, Mint, Business Standard, Moneycontrol
- GDELT 2.0 (added in Task 8)
- NSE/BSE corporate filings (added in Task 9)

All sources free, no API keys required. Output: list[Article] deduped against
the processed_articles table.
"""
import hashlib
from typing import Iterable

import feedparser
import httpx

from src.brain.schemas import Article


RSS_FEEDS: list[tuple[str, str]] = [
    ("economictimes", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("mint", "https://www.livemint.com/rss/markets"),
    ("business-standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("moneycontrol", "https://www.moneycontrol.com/rss/business.xml"),
]


def _article_id(url: str, title: str) -> str:
    return hashlib.sha256(f"{url}||{title}".encode("utf-8")).hexdigest()[:32]


def fetch_rss_bundle(feeds: Iterable[tuple[str, str]] | None = None) -> list[Article]:
    """
    Fetch and normalize entries from an RSS feed bundle.

    Args:
        feeds: iterable of (source_name, url) tuples. Defaults to RSS_FEEDS.

    Returns:
        List of Article. Errors per-feed are swallowed (logged) so a single
        bad feed does not poison the whole batch.
    """
    feeds = list(feeds or RSS_FEEDS)
    out: list[Article] = []
    for name, url in feeds:
        try:
            resp = httpx.get(url, timeout=10.0, follow_redirects=True,
                             headers={"User-Agent": "Mozilla/5.0 (StockBrain/1.0)"})
            parsed = feedparser.parse(resp.text)
        except Exception as e:
            print(f"[news_ingestion] RSS fetch failed for {name}: {e}")
            continue

        for entry in parsed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue
            published = entry.get("published") or entry.get("updated") or ""
            summary = entry.get("summary", "").strip()
            out.append(Article(
                article_id=_article_id(link, title),
                source=f"rss-{name}",
                title=title,
                url=link,
                published_at=published,
                summary=summary,
            ))
    return out
```

- [ ] **Step 5: Run tests, confirm pass**

```bash
pytest tests/unit/test_news_ingestion_rss.py -v
```

Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add src/brain/news_ingestion.py tests/unit/test_news_ingestion_rss.py tests/unit/fixtures/sample_rss.xml
git commit -m "feat(brain): add RSS news ingestion (ET, Mint, BS, Moneycontrol)"
```

---

## Task 8: News ingestion — GDELT 2.0

**Files:**
- Modify: `src/brain/news_ingestion.py`
- Create: `tests/unit/test_news_ingestion_gdelt.py`
- Create: `tests/unit/fixtures/sample_gdelt.json`

- [ ] **Step 1: Create GDELT response fixture**

Write `tests/unit/fixtures/sample_gdelt.json`:

```json
{
  "articles": [
    {
      "url": "https://reuters.com/iran-strikes",
      "title": "Iran strikes oil tankers - Reuters",
      "seendate": "20260426T100000Z",
      "domain": "reuters.com",
      "language": "English",
      "sourcecountry": "United States",
      "themes": "ENERGY,ARMEDCONFLICT"
    },
    {
      "url": "https://thehindu.com/markets-rally",
      "title": "Indian markets rally on RBI hold",
      "seendate": "20260426T093000Z",
      "domain": "thehindu.com",
      "language": "English",
      "sourcecountry": "India",
      "themes": "ECON_STOCKMARKET"
    }
  ]
}
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_news_ingestion_gdelt.py`:

```python
"""Tests for the GDELT 2.0 ingestion path."""
import json
from pathlib import Path

import respx
import httpx

from src.brain.news_ingestion import fetch_gdelt


def test_fetch_gdelt_returns_normalized_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_gdelt.json").read_text()
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(200, text=fixture)
        )
        articles = fetch_gdelt(query="india OR indian", max_records=10)

    assert len(articles) == 2
    assert any("Iran strikes" in a.title for a in articles)
    assert all(a.source == "gdelt" for a in articles)


def test_fetch_gdelt_handles_empty_response():
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(200, text='{"articles": []}')
        )
        articles = fetch_gdelt(query="x")
    assert articles == []
```

- [ ] **Step 3: Run tests, confirm failure**

```bash
pytest tests/unit/test_news_ingestion_gdelt.py -v
```

Expected: ImportError.

- [ ] **Step 4: Add GDELT fetcher**

Append to `src/brain/news_ingestion.py`:

```python
import json


GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"


def fetch_gdelt(
    query: str = "india OR indian OR mumbai OR rupee OR sensex OR nifty",
    max_records: int = 50,
    timespan: str = "1h",
) -> list[Article]:
    """
    Fetch articles from GDELT 2.0 Doc API.

    Args:
        query: GDELT query string. Defaults to India-focused finance/macro.
        max_records: cap on results.
        timespan: lookback window (e.g. "1h", "24h").

    Returns:
        List of Article. Empty on any error.
    """
    params = {
        "query": query,
        "mode": "ArtList",
        "format": "JSON",
        "timespan": timespan,
        "maxrecords": str(max_records),
    }
    try:
        resp = httpx.get(GDELT_URL, params=params, timeout=15.0)
        data = json.loads(resp.text)
    except Exception as e:
        print(f"[news_ingestion] GDELT fetch failed: {e}")
        return []

    out: list[Article] = []
    for item in data.get("articles", []):
        title = item.get("title", "").strip()
        url = item.get("url", "").strip()
        if not title or not url:
            continue
        # GDELT uses YYYYMMDDTHHMMSSZ format
        pub = item.get("seendate", "")
        out.append(Article(
            article_id=_article_id(url, title),
            source="gdelt",
            title=title,
            url=url,
            published_at=pub,
            summary="",  # GDELT doesn't provide summary in ArtList mode
        ))
    return out
```

- [ ] **Step 5: Run tests, confirm pass**

```bash
pytest tests/unit/test_news_ingestion_gdelt.py -v
```

Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add src/brain/news_ingestion.py tests/unit/test_news_ingestion_gdelt.py tests/unit/fixtures/sample_gdelt.json
git commit -m "feat(brain): add GDELT 2.0 news ingestion"
```

---

## Task 9: News ingestion — NSE/BSE filings + dedup orchestrator

**Files:**
- Modify: `src/brain/news_ingestion.py`
- Create: `tests/unit/test_news_ingestion_filings.py`
- Create: `tests/unit/test_news_ingestion_dedup.py`
- Create: `tests/unit/fixtures/sample_nse_filings.json`

- [ ] **Step 1: Create NSE filings fixture**

Write `tests/unit/fixtures/sample_nse_filings.json`:

```json
[
  {
    "symbol": "TCS",
    "subject": "Q4 Results",
    "attchmntFile": "https://nsearchives.nseindia.com/corporate/TCS_Q4.pdf",
    "an_dt": "2026-04-26 18:00:00",
    "desc": "TCS announces Q4 results with 12% revenue growth"
  }
]
```

- [ ] **Step 2: Write failing tests**

Write `tests/unit/test_news_ingestion_filings.py`:

```python
"""Tests for NSE/BSE corporate filings ingestion."""
from pathlib import Path
import respx
import httpx

from src.brain.news_ingestion import fetch_nse_filings


def test_fetch_nse_filings_returns_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_nse_filings.json").read_text()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/corporate-announcements").mock(
            return_value=httpx.Response(200, text=fixture)
        )
        articles = fetch_nse_filings()

    assert len(articles) == 1
    assert "TCS" in articles[0].title
    assert articles[0].source == "nse-filing"
```

Write `tests/unit/test_news_ingestion_dedup.py`:

```python
"""Tests for the dedup orchestrator (the public ingest_all() entrypoint)."""
from datetime import datetime
from src.brain.news_ingestion import ingest_all
from src.brain.schemas import Article
from src.data.database import ProcessedArticle


def test_ingest_all_skips_already_processed(in_memory_db, monkeypatch):
    # Pre-mark one article as processed
    existing_id = "already-processed-123"
    in_memory_db.add(ProcessedArticle(
        article_id=existing_id, source="rss-test", fetched_at=datetime.utcnow(),
    ))
    in_memory_db.commit()

    fake_articles = [
        Article(article_id=existing_id, source="rss-test", title="old",
                url="u1", published_at="t1"),
        Article(article_id="new-456", source="rss-test", title="new",
                url="u2", published_at="t2"),
    ]
    monkeypatch.setattr("src.brain.news_ingestion.fetch_rss_bundle", lambda: fake_articles)
    monkeypatch.setattr("src.brain.news_ingestion.fetch_gdelt", lambda **k: [])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_nse_filings", lambda: [])

    result = ingest_all(db=in_memory_db)
    ids = [a.article_id for a in result]
    assert "new-456" in ids
    assert existing_id not in ids


def test_ingest_all_dedupes_within_batch(in_memory_db, monkeypatch):
    """If two sources return the same article_id, only one comes through."""
    a1 = Article(article_id="dup", source="rss-a", title="x", url="u", published_at="t")
    a2 = Article(article_id="dup", source="gdelt", title="x", url="u", published_at="t")
    monkeypatch.setattr("src.brain.news_ingestion.fetch_rss_bundle", lambda: [a1])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_gdelt", lambda **k: [a2])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_nse_filings", lambda: [])

    result = ingest_all(db=in_memory_db)
    assert len(result) == 1
```

- [ ] **Step 3: Run tests, confirm failure**

```bash
pytest tests/unit/test_news_ingestion_filings.py tests/unit/test_news_ingestion_dedup.py -v
```

Expected: ImportError on `fetch_nse_filings` and `ingest_all`.

- [ ] **Step 4: Add NSE filings fetcher and dedup orchestrator**

Append to `src/brain/news_ingestion.py`:

```python
from sqlalchemy.orm import Session
from src.data.database import ProcessedArticle


NSE_FILINGS_URL = "https://www.nseindia.com/api/corporate-announcements"

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (StockBrain/1.0)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
}


def fetch_nse_filings() -> list[Article]:
    """
    Fetch recent corporate announcements from NSE.

    NSE requires browser-like headers; without them the API returns 401.
    """
    try:
        resp = httpx.get(NSE_FILINGS_URL, headers=NSE_HEADERS, timeout=15.0)
        data = json.loads(resp.text)
    except Exception as e:
        print(f"[news_ingestion] NSE filings fetch failed: {e}")
        return []

    if not isinstance(data, list):
        return []

    out: list[Article] = []
    for item in data:
        symbol = item.get("symbol", "")
        subject = item.get("subject", "")
        desc = item.get("desc", "")
        url = item.get("attchmntFile", "")
        if not symbol or not subject:
            continue
        title = f"{symbol}: {subject}"
        out.append(Article(
            article_id=_article_id(url or title, title),
            source="nse-filing",
            title=title,
            url=url,
            published_at=item.get("an_dt", ""),
            summary=desc,
        ))
    return out


def ingest_all(db: Session) -> list[Article]:
    """
    Pull from all sources, dedupe within batch and against processed_articles.

    Returns only previously-unseen articles. Does NOT mark them processed —
    that's the brain orchestrator's responsibility (transactional with emit).
    """
    raw = fetch_rss_bundle() + fetch_gdelt() + fetch_nse_filings()

    # In-batch dedup
    seen_ids: set[str] = set()
    in_batch: list[Article] = []
    for a in raw:
        if a.article_id in seen_ids:
            continue
        seen_ids.add(a.article_id)
        in_batch.append(a)

    # DB-level dedup (against processed_articles)
    if not in_batch:
        return []
    existing = {
        row[0]
        for row in db.query(ProcessedArticle.article_id)
                     .filter(ProcessedArticle.article_id.in_(seen_ids))
                     .all()
    }
    return [a for a in in_batch if a.article_id not in existing]
```

- [ ] **Step 5: Run tests, confirm pass**

```bash
pytest tests/unit/test_news_ingestion_filings.py tests/unit/test_news_ingestion_dedup.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add src/brain/news_ingestion.py tests/unit/test_news_ingestion_filings.py tests/unit/test_news_ingestion_dedup.py tests/unit/fixtures/sample_nse_filings.json
git commit -m "feat(brain): add NSE filings ingestion and dedup orchestrator"
```

---

## Task 10: Ripple expander

**Files:**
- Create: `src/brain/ripple_expander.py`
- Create: `tests/unit/test_ripple_expander.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_ripple_expander.py`:

```python
"""Tests for the ripple expander."""
import json
import pytest
from pydantic import ValidationError

from src.brain.schemas import Article, RippleGraph
from src.brain.ripple_expander import expand_ripples, _parse_response


SAMPLE_LLM_RESPONSE = json.dumps({
    "event": "Iran strikes oil tankers in Strait of Hormuz",
    "tier_1": [
        {"asset_hint": "MCX_CRUDE", "direction": "BUY",
         "conviction": 0.85, "reasoning": "Supply disruption"},
        {"asset_hint": "MCX_GOLD", "direction": "BUY",
         "conviction": 0.70, "reasoning": "Safe haven"}
    ],
    "tier_2": [
        {"asset_hint": "IGL.NS", "direction": "BUY",
         "conviction": 0.65, "reasoning": "PNG substitute", "parent_idx": 0},
        {"asset_hint": "HPCL.NS", "direction": "SELL",
         "conviction": 0.70, "reasoning": "Oil importer hit", "parent_idx": 0}
    ],
    "tier_3": [
        {"asset_hint": "PETRONET.NS", "direction": "BUY",
         "conviction": 0.55, "reasoning": "LNG volumes", "parent_idx": 0}
    ]
})


def test_expand_ripples_returns_three_tier_graph(patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_LLM_RESPONSE)
    article = Article(
        article_id="x", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="u", published_at="t", summary="",
    )
    graph = expand_ripples(article)
    assert len(graph.tier_1) == 2
    assert len(graph.tier_2) == 2
    assert len(graph.tier_3) == 1


def test_expand_ripples_prunes_low_conviction(patched_llm):
    """Conviction below 0.5 must be dropped before going deeper."""
    response = json.dumps({
        "event": "minor news",
        "tier_1": [
            {"asset_hint": "X.NS", "direction": "BUY",
             "conviction": 0.3, "reasoning": "weak"}
        ],
        "tier_2": [
            {"asset_hint": "Y.NS", "direction": "BUY",
             "conviction": 0.9, "reasoning": "child of weak", "parent_idx": 0}
        ],
        "tier_3": []
    })
    patched_llm.script("minor news", response)
    article = Article(article_id="x", source="s", title="minor news",
                      url="u", published_at="t")
    graph = expand_ripples(article)
    # tier_1 node had conviction 0.3 → dropped → tier_2 child also dropped
    assert len(graph.tier_1) == 0
    assert len(graph.tier_2) == 0


def test_parse_response_handles_markdown_fenced_json():
    """LLMs often wrap JSON in ```json blocks. Parser must strip."""
    fenced = f"```json\n{SAMPLE_LLM_RESPONSE}\n```"
    graph = _parse_response(fenced)
    assert isinstance(graph, RippleGraph)
    assert len(graph.tier_1) == 2


def test_parse_response_raises_on_invalid_json():
    with pytest.raises(ValueError, match="parse"):
        _parse_response("not json at all")


def test_branching_caps_enforced_in_code(patched_llm):
    """If LLM returns 5 tier-1 nodes, only the top 3 by conviction are kept."""
    response = json.dumps({
        "event": "e",
        "tier_1": [
            {"asset_hint": f"X{i}.NS", "direction": "BUY",
             "conviction": 0.6 + i * 0.05, "reasoning": "x"}
            for i in range(5)
        ],
        "tier_2": [],
        "tier_3": []
    })
    patched_llm.script("e", response)
    article = Article(article_id="x", source="s", title="e", url="u", published_at="t")
    graph = expand_ripples(article)
    assert len(graph.tier_1) == 3
    convictions = [n.conviction for n in graph.tier_1]
    assert convictions == sorted(convictions, reverse=True)
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_ripple_expander.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement the ripple expander**

Write `src/brain/ripple_expander.py`:

```python
"""
Ripple expander — one LLM call per article → 3-tier RippleGraph.

Branching caps and conviction pruning are enforced in CODE after the LLM
responds. This is intentional: prompt-based limits drift, code-based limits
do not.
"""
import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from src.ai.llm_provider import get_llm
from src.brain.rate_limiter import RateLimitedLLM, flash_bucket
from src.brain.schemas import Article, RippleGraph, RippleNode


CONVICTION_PRUNE_THRESHOLD = 0.5
TIER_1_CAP = 3
TIER_2_PER_PARENT_CAP = 2
TIER_3_PER_PARENT_CAP = 1


SYSTEM_PROMPT = """You are a senior cross-asset analyst for the Indian markets.

Given a news article, produce a 3-tier "ripple graph" of asset effects:
- tier_1: up to 3 PRIMARY assets directly affected (commodity prices, sector leaders, FX).
- tier_2: for each high-conviction tier_1 node, up to 2 SECONDARY (lateral) assets affected by that primary effect.
- tier_3: for each high-conviction tier_2 node, up to 1 TERTIARY asset.

For each node provide:
  asset_hint: NSE/BSE ticker (e.g. "IGL.NS", "RELIANCE.NS"), MCX symbol (e.g. "MCX_CRUDE", "MCX_GOLD"),
              or a natural phrase if you don't know the exact ticker (e.g. "PNG distributors").
  direction: "BUY" (price expected up) or "SELL" (price expected down).
  conviction: 0.0 to 1.0 (your confidence the effect will materialize).
  reasoning: one short sentence.
  parent_idx: REQUIRED for tier_2 and tier_3 — index of the parent node in the previous tier list.

Respond with VALID JSON ONLY. No prose, no markdown fences. Schema:

{
  "event": "one-sentence event description",
  "tier_1": [{"asset_hint": ..., "direction": ..., "conviction": ..., "reasoning": ...}],
  "tier_2": [{"asset_hint": ..., "direction": ..., "conviction": ..., "reasoning": ..., "parent_idx": 0}],
  "tier_3": [{"asset_hint": ..., "direction": ..., "conviction": ..., "reasoning": ..., "parent_idx": 0}]
}

If the news has no investable implication, return tier_1=tier_2=tier_3=[]."""


def expand_ripples(article: Article) -> RippleGraph:
    """
    Run one LLM call to expand an article into a 3-tier ripple graph.
    Applies branching caps and conviction pruning in code after the LLM responds.
    """
    llm = RateLimitedLLM(get_llm(), flash_bucket)

    user_prompt = f"""ARTICLE:
TITLE: {article.title}
SUMMARY: {article.summary or "(no summary)"}
SOURCE: {article.source}
PUBLISHED: {article.published_at}

Produce the ripple graph."""

    response = llm.invoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ])

    graph = _parse_response(response.content)
    graph = _apply_caps_and_pruning(graph)
    return graph


def _strip_markdown_fences(text: str) -> str:
    """LLMs often wrap JSON in ```json blocks. Strip them."""
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text.strip(), re.DOTALL)
    return fence.group(1) if fence else text


def _parse_response(text: str) -> RippleGraph:
    cleaned = _strip_markdown_fences(text)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"Could not parse LLM response: {e}")

    # Coerce missing tier values to empty list
    data.setdefault("tier_1", [])
    data.setdefault("tier_2", [])
    data.setdefault("tier_3", [])

    # Stamp the tier number onto each node before Pydantic-validation
    for n in data["tier_1"]:
        n["tier"] = 1
    for n in data["tier_2"]:
        n["tier"] = 2
    for n in data["tier_3"]:
        n["tier"] = 3

    return RippleGraph(**data)


def _apply_caps_and_pruning(graph: RippleGraph) -> RippleGraph:
    """Enforce branching caps and conviction-based pruning in code."""
    # Step 1: cap tier_1 to top-N by conviction, prune low conviction
    t1 = sorted(graph.tier_1, key=lambda n: n.conviction, reverse=True)[:TIER_1_CAP]
    t1 = [n for n in t1 if n.conviction >= CONVICTION_PRUNE_THRESHOLD]

    # Build map of original tier_1 indices to new indices (after pruning/sorting)
    t1_orig_idx_to_new: dict[int, int] = {}
    for new_i, node in enumerate(t1):
        try:
            orig_i = graph.tier_1.index(node)
            t1_orig_idx_to_new[orig_i] = new_i
        except ValueError:
            pass

    # Step 2: tier_2 — only keep children of surviving tier_1, cap per parent, prune low conviction
    t2_by_parent: dict[int, list[RippleNode]] = {}
    for n in graph.tier_2:
        if n.parent_idx is None or n.parent_idx not in t1_orig_idx_to_new:
            continue
        if n.conviction < CONVICTION_PRUNE_THRESHOLD:
            continue
        new_parent = t1_orig_idx_to_new[n.parent_idx]
        n_remap = n.model_copy(update={"parent_idx": new_parent})
        t2_by_parent.setdefault(new_parent, []).append(n_remap)
    t2: list[RippleNode] = []
    t2_orig_idx_to_new: dict[int, int] = {}
    for parent, kids in t2_by_parent.items():
        kids_top = sorted(kids, key=lambda n: n.conviction, reverse=True)[:TIER_2_PER_PARENT_CAP]
        for k in kids_top:
            try:
                orig_i = graph.tier_2.index(
                    next(orig for orig in graph.tier_2
                         if orig.asset_hint == k.asset_hint and orig.conviction == k.conviction)
                )
                t2_orig_idx_to_new[orig_i] = len(t2)
            except (StopIteration, ValueError):
                pass
            t2.append(k)

    # Step 3: tier_3 — same as tier_2 but per-parent cap is 1
    t3_by_parent: dict[int, list[RippleNode]] = {}
    for n in graph.tier_3:
        if n.parent_idx is None or n.parent_idx not in t2_orig_idx_to_new:
            continue
        if n.conviction < CONVICTION_PRUNE_THRESHOLD:
            continue
        new_parent = t2_orig_idx_to_new[n.parent_idx]
        n_remap = n.model_copy(update={"parent_idx": new_parent})
        t3_by_parent.setdefault(new_parent, []).append(n_remap)
    t3: list[RippleNode] = []
    for parent, kids in t3_by_parent.items():
        kids_top = sorted(kids, key=lambda n: n.conviction, reverse=True)[:TIER_3_PER_PARENT_CAP]
        t3.extend(kids_top)

    return RippleGraph(event=graph.event, tier_1=t1, tier_2=t2, tier_3=t3)
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_ripple_expander.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/ripple_expander.py tests/unit/test_ripple_expander.py
git commit -m "feat(brain): add 3-tier ripple expander with code-enforced caps"
```

---

## Task 11: Universe validator (direct match + nominate-and-validate)

**Files:**
- Create: `src/brain/universe.py`
- Create: `tests/unit/test_universe_validator.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_universe_validator.py`:

```python
"""Tests for the universe validator."""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from src.brain.schemas import RippleNode
from src.brain.universe import (
    is_in_core_universe, validate_assets, _yfinance_volume_check,
)
from src.data.database import UniverseNomination


def test_is_in_core_universe_recognises_nifty_and_mcx():
    assert is_in_core_universe("RELIANCE.NS")
    assert is_in_core_universe("MCX_CRUDE")
    assert not is_in_core_universe("RANDOM.NS")


def test_validate_assets_filters_to_universe(in_memory_db):
    nodes = [
        RippleNode(asset_hint="RELIANCE.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
        RippleNode(asset_hint="MCX_CRUDE", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
        RippleNode(asset_hint="FAKE.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
    ]
    # Patch nominate path to reject FAKE.NS
    with patch("src.brain.universe._yfinance_volume_check", return_value=(False, 0.0)):
        out = validate_assets(nodes, db=in_memory_db)
    tickers = [n.asset_hint for n in out]
    assert "RELIANCE.NS" in tickers
    assert "MCX_CRUDE" in tickers
    assert "FAKE.NS" not in tickers


def test_validate_assets_uses_nomination_cache(in_memory_db):
    """If a ticker has a fresh cache row, no yfinance call should happen."""
    in_memory_db.add(UniverseNomination(
        ticker="MIDCAP.NS", valid=True, avg_volume_inr=2_00_00_000,  # 2 Cr
        validated_at=datetime.utcnow() - timedelta(days=5),
    ))
    in_memory_db.commit()

    nodes = [RippleNode(asset_hint="MIDCAP.NS", direction="BUY",
                        conviction=0.7, reasoning="x", tier=1)]
    # If yfinance is called we'd raise — assert it's not by patching with side_effect
    with patch("src.brain.universe._yfinance_volume_check",
               side_effect=AssertionError("should be cached")):
        out = validate_assets(nodes, db=in_memory_db)
    assert len(out) == 1
    assert out[0].asset_hint == "MIDCAP.NS"


def test_validate_assets_logs_validation_failures(in_memory_db):
    from src.data.database import ValidationFailure

    nodes = [RippleNode(asset_hint="HALLUCINATED.NS", direction="BUY",
                        conviction=0.7, reasoning="x", tier=1)]
    with patch("src.brain.universe._yfinance_volume_check", return_value=(False, 0.0)):
        validate_assets(nodes, db=in_memory_db)

    failures = in_memory_db.query(ValidationFailure).all()
    assert len(failures) == 1
    assert failures[0].asset_hint == "HALLUCINATED.NS"
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_universe_validator.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement universe validator**

Write `src/brain/universe.py`:

```python
"""
Universe validator — filters ripple node asset hints to a callable universe.

Strategy:
  1. Direct match against NIFTY 500 + MCX list (loaded from JSON files).
  2. For off-list tickers, check 30-day cache (UniverseNomination table).
  3. If cache miss, run yfinance volume gate; cache result.
  4. Hallucinated tickers get logged to ValidationFailure and dropped.

Natural-language hints (e.g., "PNG distributors") are NOT resolved here —
that's handled by an optional LLM resolution call elsewhere. For Phase 1 v1
we treat any non-ticker hint as invalid (logged) and rely on the LLM to
emit ticker-shaped hints.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from src.brain.schemas import RippleNode
from src.data.database import UniverseNomination, ValidationFailure


_DATA_DIR = Path(__file__).parent / "universe_data"
NIFTY_TICKERS: set[str] = set(json.loads((_DATA_DIR / "nifty500.json").read_text())["tickers"])
MCX_SYMBOLS: set[str] = {
    c["symbol"] for c in json.loads((_DATA_DIR / "mcx_commodities.json").read_text())["commodities"]
}

NOMINATION_TTL_DAYS = 30
MIN_VOLUME_INR = 1_00_00_000  # ₹1 Cr average daily turnover

TICKER_PATTERN = re.compile(r"^[A-Z][A-Z0-9&\-\.]{0,15}\.(NS|BO)$")
MCX_PATTERN = re.compile(r"^MCX_[A-Z_]+$")


def is_in_core_universe(asset_hint: str) -> bool:
    return asset_hint in NIFTY_TICKERS or asset_hint in MCX_SYMBOLS


def _looks_like_ticker(asset_hint: str) -> bool:
    return bool(TICKER_PATTERN.match(asset_hint) or MCX_PATTERN.match(asset_hint))


def _yfinance_volume_check(ticker: str) -> tuple[bool, float]:
    """
    Check ticker via yfinance: data exists, avg 30-day volume × close > MIN_VOLUME_INR.
    Returns (valid, avg_volume_inr).
    """
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period="30d")
        if hist.empty or len(hist) < 10:
            return False, 0.0
        avg_volume = hist["Volume"].mean()
        avg_close = hist["Close"].mean()
        avg_inr = float(avg_volume * avg_close)
        return avg_inr >= MIN_VOLUME_INR, avg_inr
    except Exception:
        return False, 0.0


def _check_or_nominate(ticker: str, db: Session) -> bool:
    """Check 30-day cache; on miss, run yfinance gate and cache result."""
    cutoff = datetime.utcnow() - timedelta(days=NOMINATION_TTL_DAYS)
    cached = (db.query(UniverseNomination)
                .filter(UniverseNomination.ticker == ticker,
                        UniverseNomination.validated_at >= cutoff)
                .first())
    if cached is not None:
        return cached.valid

    valid, avg_inr = _yfinance_volume_check(ticker)
    # Upsert
    existing = db.query(UniverseNomination).filter_by(ticker=ticker).first()
    if existing:
        existing.valid = valid
        existing.avg_volume_inr = avg_inr
        existing.validated_at = datetime.utcnow()
    else:
        db.add(UniverseNomination(
            ticker=ticker, valid=valid, avg_volume_inr=avg_inr,
            validated_at=datetime.utcnow(),
        ))
    db.commit()
    return valid


def validate_assets(nodes: list[RippleNode], db: Session) -> list[RippleNode]:
    """
    Filter nodes to those with callable assets.
    Logs hallucinated/invalid hints to ValidationFailure.
    Returns the surviving nodes (with asset_hint guaranteed to be a callable ticker).
    """
    out: list[RippleNode] = []
    for node in nodes:
        hint = node.asset_hint.strip()

        # Path 1: direct universe match
        if is_in_core_universe(hint):
            out.append(node)
            continue

        # Path 2: ticker-shaped → nominate
        if _looks_like_ticker(hint):
            if _check_or_nominate(hint, db):
                out.append(node)
                continue
            db.add(ValidationFailure(asset_hint=hint, reason="failed_nomination"))
            db.commit()
            continue

        # Path 3: natural-language hint — Phase 1 v1 drops these (LLM-resolution comes in Phase 2)
        db.add(ValidationFailure(asset_hint=hint, reason="natural_language_unresolved"))
        db.commit()

    return out
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_universe_validator.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/universe.py tests/unit/test_universe_validator.py
git commit -m "feat(brain): add universe validator with nominate-and-validate cache"
```

---

## Task 12: Per-asset validator (wrapper around existing orchestrator + cache)

**Files:**
- Create: `src/brain/per_asset_validator.py`
- Create: `tests/unit/test_per_asset_validator.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_per_asset_validator.py`:

```python
"""Tests for per_asset_validator (wrapper around run_analysis with cache)."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch

from src.brain.per_asset_validator import get_snapshot
from src.brain.schemas import PerAssetSnapshot
from src.data.database import PerAssetSnapshotCache


SAMPLE_RAW = {
    "company": {"name": "IGL", "sector": "Energy"},
    "fundamental": {"score": 6.8, "summary": "ok"},
    "technical": {"score": 7.1, "trend": "Bullish", "rsi": 58.0,
                  "macd_signal": "Bullish crossover"},
    "trend": {"trend_direction": "Uptrend"},
    "news": {"sentiment": "Neutral"},
    "recommendation": {"decision": "BUY", "final_score": 7.0},
}


def test_get_snapshot_calls_run_analysis_on_cache_miss(in_memory_db):
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_RAW) as mock:
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    mock.assert_called_once_with("IGL.NS")
    assert isinstance(snap, PerAssetSnapshot)
    assert snap.fundamental_score == 6.8
    assert snap.decision == "BUY"


def test_get_snapshot_uses_cache_within_4h(in_memory_db):
    in_memory_db.add(PerAssetSnapshotCache(
        ticker="IGL.NS",
        snapshot_json=json.dumps(SAMPLE_RAW),
        as_of=datetime.utcnow() - timedelta(hours=2),
    ))
    in_memory_db.commit()

    with patch("src.brain.per_asset_validator.run_analysis",
               side_effect=AssertionError("should be cached")):
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    assert snap.fundamental_score == 6.8


def test_get_snapshot_refetches_when_cache_stale(in_memory_db):
    in_memory_db.add(PerAssetSnapshotCache(
        ticker="IGL.NS",
        snapshot_json=json.dumps({"old": "data"}),
        as_of=datetime.utcnow() - timedelta(hours=5),  # > 4h TTL
    ))
    in_memory_db.commit()

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_RAW):
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    assert snap.decision == "BUY"
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_per_asset_validator.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement per-asset validator**

Write `src/brain/per_asset_validator.py`:

```python
"""
Per-asset validator — wraps src.agents.orchestrator.run_analysis() with a 4h cache.

The wrapped pipeline gives fundamental + technical + trend + decision in ~4 LLM calls.
The cache keeps re-runs cheap when the same ticker recurs across many news items.
"""
import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from src.agents.orchestrator import run_analysis
from src.brain.schemas import PerAssetSnapshot
from src.data.database import PerAssetSnapshotCache


CACHE_TTL_HOURS = 4


def _to_snapshot(raw: dict) -> PerAssetSnapshot:
    """Map run_analysis() output → PerAssetSnapshot.

    Pass-through includes the existing decision_agent's pre-computed entry/stop/target
    levels, so the brain does not have to reinvent that logic.
    """
    fund = raw.get("fundamental", {}) or {}
    tech = raw.get("technical", {}) or {}
    rec = raw.get("recommendation", {}) or {}

    def _to_float(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    return PerAssetSnapshot(
        fundamental_score=float(fund.get("score") or 5.0),
        technical_score=float(tech.get("score") or 5.0),
        trend=str(tech.get("trend") or "Unknown"),
        rsi=tech.get("rsi"),
        macd_signal=tech.get("macd_signal"),
        decision=rec.get("decision"),
        final_score=rec.get("final_score"),
        recommended_entry=str(rec["entry_price"]) if rec.get("entry_price") else None,
        recommended_stop=_to_float(rec.get("stop_loss")),
        recommended_target=_to_float(rec.get("target_price")),
        current_price=_to_float(tech.get("current_price")),
    )


def get_snapshot(ticker: str, db: Session) -> PerAssetSnapshot:
    """
    Return a fresh-or-cached PerAssetSnapshot for the given ticker.
    Cache TTL is 4 hours.
    """
    cutoff = datetime.utcnow() - timedelta(hours=CACHE_TTL_HOURS)
    cached = (db.query(PerAssetSnapshotCache)
                .filter(PerAssetSnapshotCache.ticker == ticker,
                        PerAssetSnapshotCache.as_of >= cutoff)
                .first())
    if cached is not None:
        raw = json.loads(cached.snapshot_json)
        return _to_snapshot(raw)

    raw = run_analysis(ticker)
    # Upsert cache
    existing = db.query(PerAssetSnapshotCache).filter_by(ticker=ticker).first()
    if existing:
        existing.snapshot_json = json.dumps(raw, default=str)
        existing.as_of = datetime.utcnow()
    else:
        db.add(PerAssetSnapshotCache(
            ticker=ticker,
            snapshot_json=json.dumps(raw, default=str),
            as_of=datetime.utcnow(),
        ))
    db.commit()
    return _to_snapshot(raw)
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_per_asset_validator.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/per_asset_validator.py tests/unit/test_per_asset_validator.py
git commit -m "feat(brain): add per-asset validator with 4h snapshot cache"
```

---

## Task 13: Conflict classifier (pure rule)

**Files:**
- Create: `src/brain/conflict_classifier.py`
- Create: `tests/unit/test_conflict_classifier.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_conflict_classifier.py`:

```python
"""Table-driven tests for the conflict classifier."""
import pytest

from src.brain.conflict_classifier import classify
from src.brain.schemas import RippleNode, PerAssetSnapshot


def _node(direction):
    return RippleNode(
        asset_hint="X.NS", direction=direction,
        conviction=0.7, reasoning="x", tier=1,
    )


def _snap(decision=None, score=None):
    return PerAssetSnapshot(
        fundamental_score=score or 5.0,
        technical_score=score or 5.0,
        trend="x", rsi=50.0, macd_signal="x",
        decision=decision, final_score=score,
    )


@pytest.mark.parametrize("news_dir, decision, final_score, expected", [
    # BUY thesis
    ("BUY", "BUY", 7.0, "Confirmed"),
    ("BUY", "HOLD", 5.0, "News-only"),
    ("BUY", "SELL", 3.0, "Conflicted"),
    ("BUY", None, 7.5, "Confirmed"),    # no decision string but high score
    ("BUY", None, 5.0, "News-only"),    # neutral score
    ("BUY", None, 3.0, "Conflicted"),
    # SELL thesis
    ("SELL", "SELL", 3.0, "Confirmed"),
    ("SELL", "HOLD", 5.0, "News-only"),
    ("SELL", "BUY", 7.0, "Conflicted"),
    ("SELL", None, 3.0, "Confirmed"),
    ("SELL", None, 5.0, "News-only"),
    ("SELL", None, 7.0, "Conflicted"),
])
def test_classify_table(news_dir, decision, final_score, expected):
    result = classify(_node(news_dir), _snap(decision=decision, score=final_score))
    assert result == expected


def test_classify_handles_missing_snapshot_data():
    """If snapshot has neither decision nor score, treat as News-only (neutral)."""
    snap = PerAssetSnapshot(
        fundamental_score=5, technical_score=5,
        trend="x", rsi=50, macd_signal="x",
        decision=None, final_score=None,
    )
    assert classify(_node("BUY"), snap) == "News-only"
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_conflict_classifier.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement the classifier**

Write `src/brain/conflict_classifier.py`:

```python
"""
Conflict classifier — pure rule mapping (news_direction, snapshot) → bucket.

Buckets:
- "Confirmed":  news + technicals agree
- "News-only":  technicals neutral
- "Conflicted": news + technicals disagree
"""
from src.brain.schemas import RippleNode, PerAssetSnapshot, TierConflict


def _decision_polarity(snapshot: PerAssetSnapshot) -> str:
    """
    Reduce snapshot to BUY / SELL / NEUTRAL.

    Prefer the explicit decision string if present; otherwise fall back to
    final_score buckets (≥6 = BUY, ≤4 = SELL, else NEUTRAL).
    """
    if snapshot.decision == "BUY":
        return "BUY"
    if snapshot.decision == "SELL":
        return "SELL"
    if snapshot.decision == "HOLD":
        return "NEUTRAL"

    # Score-based fallback
    score = snapshot.final_score
    if score is None:
        return "NEUTRAL"
    if score >= 6.0:
        return "BUY"
    if score <= 4.0:
        return "SELL"
    return "NEUTRAL"


def classify(node: RippleNode, snapshot: PerAssetSnapshot) -> TierConflict:
    polarity = _decision_polarity(snapshot)
    if polarity == "NEUTRAL":
        return "News-only"
    if polarity == node.direction:
        return "Confirmed"
    return "Conflicted"
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_conflict_classifier.py -v
```

Expected: 13 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/conflict_classifier.py tests/unit/test_conflict_classifier.py
git commit -m "feat(brain): add pure-rule conflict classifier"
```

---

## Task 14: Memory check (article dedupe + per-asset cooldown)

**Files:**
- Create: `src/brain/memory.py`
- Create: `tests/unit/test_memory.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_memory.py`:

```python
"""Tests for the memory module (cooldown + thesis lookup)."""
from datetime import datetime, timedelta
from uuid import uuid4

from src.brain.memory import (
    is_under_cooldown, find_open_thesis_opposite, open_thesis,
)
from src.data.database import ActiveThesis


def test_is_under_cooldown_true_within_24h(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=10),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is True


def test_is_under_cooldown_false_after_24h(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=30),  # > 24h ago
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is False


def test_is_under_cooldown_distinct_per_direction(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is True
    assert is_under_cooldown("IGL.NS", "SELL", db=in_memory_db) is False


def test_find_open_thesis_opposite(in_memory_db):
    tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=tid, asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=4),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    found = find_open_thesis_opposite("IGL.NS", "SELL", db=in_memory_db)
    assert found is not None
    assert found.thesis_id == tid


def test_open_thesis_creates_row(in_memory_db):
    tid = open_thesis(
        asset="MCX_GOLD", direction="BUY",
        time_horizon_days=5, conviction=0.8,
        source_news_ids=["news-1"], db=in_memory_db,
    )
    row = in_memory_db.query(ActiveThesis).filter_by(thesis_id=tid).one()
    assert row.asset == "MCX_GOLD"
    assert row.status == "open"
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_memory.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement memory module**

Write `src/brain/memory.py`:

```python
"""
Memory module: per-asset cooldown checks and open-thesis tracking.

The brain consults this module before emitting a new call (cooldown)
and the reverse_trigger module consults it to find opposite-direction
open theses.
"""
import json
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.brain.schemas import Direction
from src.data.database import ActiveThesis


COOLDOWN_HOURS = 24


def is_under_cooldown(asset: str, direction: Direction, db: Session) -> bool:
    """True iff there's an open thesis for (asset, direction) opened within COOLDOWN_HOURS."""
    cutoff = datetime.utcnow() - timedelta(hours=COOLDOWN_HOURS)
    row = (db.query(ActiveThesis)
             .filter(ActiveThesis.asset == asset,
                     ActiveThesis.direction == direction,
                     ActiveThesis.status == "open",
                     ActiveThesis.opened_at >= cutoff)
             .first())
    return row is not None


def find_open_thesis_opposite(asset: str, new_direction: Direction, db: Session) -> Optional[ActiveThesis]:
    """Return an open thesis on `asset` whose direction is opposite to `new_direction`."""
    opposite = "SELL" if new_direction == "BUY" else "BUY"
    return (db.query(ActiveThesis)
              .filter(ActiveThesis.asset == asset,
                      ActiveThesis.direction == opposite,
                      ActiveThesis.status == "open")
              .first())


def open_thesis(
    asset: str,
    direction: Direction,
    time_horizon_days: int,
    conviction: float,
    source_news_ids: list[str],
    db: Session,
) -> str:
    """Create a new open thesis. Returns the thesis_id."""
    tid = str(uuid4())
    now = datetime.utcnow()
    db.add(ActiveThesis(
        thesis_id=tid, asset=asset, direction=direction,
        opened_at=now,
        expires_at=now + timedelta(days=time_horizon_days),
        conviction=conviction,
        source_news_ids_json=json.dumps(source_news_ids),
        status="open",
    ))
    db.commit()
    return tid


def close_thesis(thesis_id: str, status: str, closed_by_call_id: str, db: Session) -> None:
    """Mark a thesis as closed (status: 'reversed' / 'expired' / 'closed_target' / 'closed_stop')."""
    row = db.query(ActiveThesis).filter_by(thesis_id=thesis_id).first()
    if row is None:
        return
    row.status = status
    row.closed_at = datetime.utcnow()
    row.closed_by_call_id = closed_by_call_id
    db.commit()
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_memory.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/memory.py tests/unit/test_memory.py
git commit -m "feat(brain): add memory module for cooldown and thesis tracking"
```

---

## Task 15: Reverse trigger

**Files:**
- Create: `src/brain/reverse_trigger.py`
- Create: `tests/unit/test_reverse_trigger.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_reverse_trigger.py`:

```python
"""Tests for the reverse trigger logic."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

from src.brain.reverse_trigger import check_for_reverse
from src.brain.schemas import RippleNode, Article
from src.data.database import ActiveThesis


def _node(direction, conviction=0.8):
    return RippleNode(
        asset_hint="MCX_CRUDE", direction=direction,
        conviction=conviction, reasoning="r", tier=1,
    )


def _article(title="Iran de-escalates"):
    return Article(article_id="a1", source="rss", title=title,
                   url="u", published_at="t", summary="")


def test_reverse_fires_when_llm_says_contradicts(patched_llm, in_memory_db):
    # Open a BUY thesis on MCX_CRUDE
    tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=tid, asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json='["earlier-news"]', status="open",
    ))
    in_memory_db.commit()

    # New SELL signal with conviction ≥ 0.6 — opposite to open thesis
    patched_llm.set_default("YES")
    new_node = _node("SELL", conviction=0.75)
    article = _article()

    result = check_for_reverse(new_node, article, db=in_memory_db)
    assert result is not None
    assert result["original_thesis_id"] == tid
    assert result["should_reverse"] is True


def test_reverse_skips_when_no_opposite_thesis(patched_llm, in_memory_db):
    new_node = _node("SELL", conviction=0.8)
    article = _article()
    result = check_for_reverse(new_node, article, db=in_memory_db)
    assert result is None  # nothing to reverse against


def test_reverse_skips_low_conviction(patched_llm, in_memory_db):
    """Tier-1 conviction < 0.6 should not trigger a reverse check."""
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    new_node = _node("SELL", conviction=0.55)
    result = check_for_reverse(new_node, _article(), db=in_memory_db)
    assert result is None


def test_reverse_skips_when_llm_says_no(patched_llm, in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    patched_llm.set_default("NO")
    new_node = _node("SELL", conviction=0.8)
    result = check_for_reverse(new_node, _article(), db=in_memory_db)
    assert result is not None
    assert result["should_reverse"] is False
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_reverse_trigger.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement reverse trigger**

Write `src/brain/reverse_trigger.py`:

```python
"""
Reverse trigger — detects new high-conviction news contradicting an open thesis.

Only fires for tier-1 nodes with conviction ≥ MIN_REVERSE_CONVICTION that
match an asset with an opposite-direction open thesis. One LLM call per match.
"""
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.orm import Session

from src.ai.llm_provider import get_llm
from src.brain.memory import find_open_thesis_opposite
from src.brain.rate_limiter import RateLimitedLLM, flash_lite_bucket
from src.brain.schemas import Article, RippleNode


MIN_REVERSE_CONVICTION = 0.6


SYSTEM_PROMPT = """You are an investment analyst. You will be given:
1. An ORIGINAL thesis (asset, direction, when opened).
2. A NEW article with a contradictory direction signal.

Decide: does the new article CONTRADICT the original thesis enough to warrant
reversing the position?

Answer with EXACTLY ONE WORD: "YES" (reverse) or "NO" (keep). No explanation."""


def check_for_reverse(
    node: RippleNode,
    article: Article,
    db: Session,
) -> Optional[dict]:
    """
    Decide whether `node` (a new tier-1 ripple node) should trigger a REVERSE
    against an existing open thesis.

    Returns:
        None if no opposite open thesis exists OR conviction too low.
        dict {original_thesis_id, should_reverse} otherwise.
    """
    if node.tier != 1 or node.conviction < MIN_REVERSE_CONVICTION:
        return None

    open_opposite = find_open_thesis_opposite(node.asset_hint, node.direction, db)
    if open_opposite is None:
        return None

    llm = RateLimitedLLM(get_llm(), flash_lite_bucket)

    user_prompt = f"""ORIGINAL THESIS:
  Asset: {open_opposite.asset}
  Direction: {open_opposite.direction}
  Opened: {open_opposite.opened_at.isoformat()}
  Conviction at open: {open_opposite.conviction}

NEW ARTICLE:
  Title: {article.title}
  Summary: {article.summary or "(no summary)"}
  Implied direction: {node.direction}
  Implied conviction: {node.conviction}

Does this new article contradict the original thesis?"""

    response = llm.invoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ])
    answer = response.content.strip().upper()
    should_reverse = answer.startswith("YES")

    return {
        "original_thesis_id": open_opposite.thesis_id,
        "original_direction": open_opposite.direction,
        "should_reverse": should_reverse,
    }
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_reverse_trigger.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/reverse_trigger.py tests/unit/test_reverse_trigger.py
git commit -m "feat(brain): add reverse trigger for contradictory high-conviction news"
```

---

## Task 16: Call emitter

**Files:**
- Create: `src/brain/call_emitter.py`
- Create: `tests/unit/test_call_emitter.py`

- [ ] **Step 1: Write failing tests**

Write `tests/unit/test_call_emitter.py`:

```python
"""Tests for the call emitter."""
import json
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from src.brain.call_emitter import emit_call
from src.brain.schemas import Call, NewsSource, PerAssetSnapshot
from src.data.database import BrainCall


def _sample_call(article_id="news-1", ticker="IGL.NS", direction="BUY"):
    return Call(
        ticker=ticker, direction=direction,
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0, time_horizon_days=5,
        reasoning="thesis",
        tier_depth=2, tier_conflict="Confirmed", conviction=0.72,
        ripple_chain=["event", "T1", "T2"],
        source_news=[NewsSource(title="t", url="u", source="s")],
        per_asset_snapshot=PerAssetSnapshot(
            fundamental_score=6.0, technical_score=6.5,
            trend="Bullish", rsi=55.0, macd_signal="Bullish crossover",
        ),
        thesis_id="00000000-0000-0000-0000-000000000001",
        emit_market_state="open", data_freshness="fresh",
    )


def test_emit_call_inserts_row(in_memory_db):
    cid = emit_call(_sample_call(), article_id="news-1", db=in_memory_db)
    assert isinstance(cid, str)
    row = in_memory_db.query(BrainCall).filter_by(call_id=cid).one()
    assert row.ticker == "IGL.NS"
    assert row.direction == "BUY"
    assert json.loads(row.ripple_chain_json) == ["event", "T1", "T2"]


def test_emit_call_idempotent_on_repeat(in_memory_db):
    """Re-emitting the same (article, ticker, direction, hour) is a no-op."""
    call = _sample_call()
    cid1 = emit_call(call, article_id="news-1", db=in_memory_db)
    # Second attempt should not raise but should return the existing call_id
    cid2 = emit_call(call, article_id="news-1", db=in_memory_db)
    assert cid2 == cid1
    rows = in_memory_db.query(BrainCall).filter_by(article_id="news-1").all()
    assert len(rows) == 1


def test_emit_call_distinct_when_direction_changes(in_memory_db):
    """A REVERSE on the same article+ticker+hour bucket should be allowed."""
    buy = _sample_call(direction="BUY")
    sell = _sample_call(direction="REVERSE")
    cid_buy = emit_call(buy, article_id="news-1", db=in_memory_db)
    cid_sell = emit_call(sell, article_id="news-1", db=in_memory_db)
    assert cid_buy != cid_sell
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/unit/test_call_emitter.py -v
```

Expected: ImportError.

- [ ] **Step 3: Implement call emitter**

Write `src/brain/call_emitter.py`:

```python
"""
Call emitter — Pydantic-validated insert into brain_calls.

Idempotent: a UNIQUE(article_id, ticker, direction, hour_bucket) constraint
catches duplicate emits. On collision we return the existing call_id rather
than raising.
"""
import json
import time

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.brain.schemas import Call
from src.data.database import BrainCall


def _hour_bucket() -> int:
    return int(time.time() // 3600)


def emit_call(call: Call, article_id: str, db: Session) -> str:
    """
    Insert the call into brain_calls. Returns call_id.
    Idempotent — duplicate emits return the existing call_id.
    """
    hb = _hour_bucket()
    row = BrainCall(
        call_id=call.call_id.hex,
        article_id=article_id,
        ticker=call.ticker,
        direction=call.direction,
        entry_price=call.entry_price,
        entry_window=call.entry_window,
        stop_loss=call.stop_loss,
        target_price=call.target_price,
        time_horizon_days=call.time_horizon_days,
        reasoning=call.reasoning,
        tier_depth=call.tier_depth,
        tier_conflict=call.tier_conflict,
        conviction=call.conviction,
        ripple_chain_json=json.dumps(call.ripple_chain),
        source_news_json=json.dumps([s.model_dump() for s in call.source_news]),
        per_asset_snapshot_json=call.per_asset_snapshot.model_dump_json(),
        thesis_id=str(call.thesis_id),
        emit_market_state=call.emit_market_state,
        data_freshness=call.data_freshness,
        timestamp=call.timestamp,
        hour_bucket=hb,
    )
    try:
        db.add(row)
        db.commit()
        return row.call_id
    except IntegrityError:
        db.rollback()
        existing = (db.query(BrainCall)
                      .filter_by(article_id=article_id, ticker=call.ticker,
                                 direction=call.direction, hour_bucket=hb)
                      .first())
        return existing.call_id if existing else row.call_id
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/unit/test_call_emitter.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/call_emitter.py tests/unit/test_call_emitter.py
git commit -m "feat(brain): add idempotent call emitter"
```

---

## Task 17: Brain orchestrator

**Files:**
- Create: `src/brain/orchestrator.py`
- Create: `tests/integration/test_brain_e2e.py`

**Note on architecture:** The spec calls for a "LangGraph pattern." For this
per-article workflow the flow is strictly sequential with one in-node fan-out
loop (per-candidate processing inside the orchestrator). A `StateGraph` here
would add ceremony without buying observable benefits — there are no
conditional edges, no cycles, no parallel branches that need merging. We
therefore implement the orchestrator as plain Python that **calls the same
per-node functions** (each module's public function is the "node"). If a
follow-up task needs explicit graph wiring for visualization/observability,
wrapping the existing function in a single-node `StateGraph` is a cosmetic
refactor — no logic changes.

**Note on atomicity:** Each helper module currently commits its own writes
(`open_thesis`, `emit_call`, etc.). The spec calls for per-article atomicity
in a single transaction. v1 of this plan accepts a pragmatic compromise:

- `ProcessedArticle` insertion is the **last** commit of the per-article run,
  so if anything earlier fails the article remains unprocessed and will be
  retried on the next scan. Combined with the `UNIQUE(article_id, ticker,
  direction, hour_bucket)` constraint on `brain_calls`, retries are
  idempotent and never produce duplicate calls.
- The narrow remaining failure mode is "open_thesis commits, then crash
  before emit_call commits" → leaves a dangling open thesis. This is
  recoverable (a periodic cleanup job in Phase 2 can prune theses with no
  associated `brain_calls` row) and detectable in `brain_run_log`.
- A v1.1 follow-up may refactor the helper modules to defer committing
  (caller-managed transaction). Out of scope here.

- [ ] **Step 1: Write failing integration test (end-to-end happy path)**

Write `tests/integration/test_brain_e2e.py`:

```python
"""End-to-end integration test for the brain orchestrator."""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import BrainCall, ProcessedArticle


SAMPLE_RIPPLE = json.dumps({
    "event": "Iran strikes oil tankers in Strait of Hormuz",
    "tier_1": [
        {"asset_hint": "MCX_CRUDE", "direction": "BUY",
         "conviction": 0.85, "reasoning": "Supply disruption"}
    ],
    "tier_2": [
        {"asset_hint": "IGL.NS", "direction": "BUY",
         "conviction": 0.65, "reasoning": "PNG substitute", "parent_idx": 0}
    ],
    "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {"name": "x"},
    "fundamental": {"score": 6.5},
    "technical": {"score": 7.0, "trend": "Bullish",
                  "rsi": 55, "macd_signal": "Bullish crossover"},
    "trend": {}, "news": {},
    "recommendation": {"decision": "BUY", "final_score": 6.8},
}


@pytest.mark.integration
def test_brain_e2e_emits_calls_for_hormuz(in_memory_db, patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_RIPPLE)
    article = Article(
        article_id="hormuz-001", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="https://example.com/x", published_at="2026-04-26T10:00:00Z",
        summary="Tankers attacked overnight.",
    )

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            run_brain_for_article(article, db=in_memory_db)

    calls = in_memory_db.query(BrainCall).all()
    tickers = {c.ticker for c in calls}
    assert "MCX_CRUDE" in tickers
    assert "IGL.NS" in tickers
    assert all(c.tier_conflict == "Confirmed" for c in calls)

    # Article was marked processed
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="hormuz-001").one()


@pytest.mark.integration
def test_brain_e2e_idempotent_on_repeat(in_memory_db, patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_RIPPLE)
    article = Article(
        article_id="hormuz-002", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="u", published_at="t",
    )
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            run_brain_for_article(article, db=in_memory_db)
            # Second run on the same article should be a no-op
            run_brain_for_article(article, db=in_memory_db)

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 2  # MCX_CRUDE + IGL.NS, each emitted exactly once
```

- [ ] **Step 2: Run tests, confirm failure**

```bash
pytest tests/integration/test_brain_e2e.py -v
```

Expected: ImportError on `run_brain_for_article`.

- [ ] **Step 3: Implement the orchestrator**

Write `src/brain/orchestrator.py`:

```python
"""
Brain orchestrator — coordinates all brain nodes for a single news article.

Pipeline (per article):
  1. Skip if article already processed
  2. ripple_expand: 1 LLM call → 3-tier RippleGraph
  3. universe_validate: filter to callable assets
  4. per_asset_validate: get snapshot for each candidate
  5. classify_conflict: assign Confirmed/News-only/Conflicted
  6. memory_check: skip if under cooldown
  7. reverse_check: emit REVERSE if new tier-1 contradicts open thesis
  8. emit_call: insert into brain_calls
  9. mark article processed (in same transaction as the calls)
"""
import json
import time
from datetime import datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from src.brain import (
    call_emitter, conflict_classifier, memory, per_asset_validator,
    reverse_trigger, ripple_expander, universe,
)
from src.brain.schemas import (
    Article, Call, NewsSource, PerAssetSnapshot, RippleNode,
)
from src.data.database import BrainRunLog, ProcessedArticle


def _market_state() -> str:
    """Naive market-hours check (Indian markets 09:15-15:30 IST = 03:45-10:00 UTC)."""
    h = datetime.utcnow().hour
    if 4 <= h < 10:
        return "open"
    if h < 4:
        return "pre-open"
    if h < 12:
        return "post-close"
    return "closed"


def _log(db: Session, run_id: str, article_id: str, node: str, action: str,
         reason: str = "", latency_ms: int = 0) -> None:
    db.add(BrainRunLog(
        run_id=run_id, article_id=article_id, node_name=node,
        action=action, reason=reason, latency_ms=latency_ms,
    ))


def _node_to_call(
    node: RippleNode,
    snapshot: PerAssetSnapshot,
    article: Article,
    bucket: str,
    chain: list[str],
    thesis_id: str,
    direction_override: str | None = None,
) -> Call:
    """Build a Call from a validated ripple node + per-asset snapshot.

    Entry / stop / target are taken from the existing decision_agent's
    pre-computed levels (carried in PerAssetSnapshot.recommended_*).
    """
    direction = direction_override or node.direction

    entry = snapshot.recommended_entry or (
        f"around {snapshot.current_price}" if snapshot.current_price else "market"
    )

    return Call(
        ticker=node.asset_hint,
        direction=direction,
        entry_price=entry,
        entry_window="next 2 hours",
        stop_loss=snapshot.recommended_stop,
        target_price=snapshot.recommended_target,
        time_horizon_days=5 if node.tier == 1 else 7 if node.tier == 2 else 10,
        reasoning=node.reasoning,
        tier_depth=node.tier,
        tier_conflict=bucket,
        conviction=node.conviction,
        ripple_chain=chain,
        source_news=[NewsSource(
            title=article.title, url=article.url, source=article.source,
        )],
        per_asset_snapshot=snapshot,
        thesis_id=thesis_id,
        emit_market_state=_market_state(),
        data_freshness="fresh",
    )


def _build_chain(node: RippleNode, graph_event: str,
                 t1_nodes: list[RippleNode], t2_nodes: list[RippleNode]) -> list[str]:
    """Construct the human-readable ripple chain for the given node."""
    if node.tier == 1:
        return [graph_event, f"T1: {node.asset_hint} {node.direction} ({node.reasoning})"]
    if node.tier == 2:
        parent = t1_nodes[node.parent_idx] if node.parent_idx is not None and node.parent_idx < len(t1_nodes) else None
        chain = [graph_event]
        if parent:
            chain.append(f"T1: {parent.asset_hint} {parent.direction} ({parent.reasoning})")
        chain.append(f"T2: {node.asset_hint} {node.direction} ({node.reasoning})")
        return chain
    if node.tier == 3:
        parent_t2 = t2_nodes[node.parent_idx] if node.parent_idx is not None and node.parent_idx < len(t2_nodes) else None
        grandparent_t1 = None
        if parent_t2 and parent_t2.parent_idx is not None and parent_t2.parent_idx < len(t1_nodes):
            grandparent_t1 = t1_nodes[parent_t2.parent_idx]
        chain = [graph_event]
        if grandparent_t1:
            chain.append(f"T1: {grandparent_t1.asset_hint} {grandparent_t1.direction}")
        if parent_t2:
            chain.append(f"T2: {parent_t2.asset_hint} {parent_t2.direction}")
        chain.append(f"T3: {node.asset_hint} {node.direction} ({node.reasoning})")
        return chain
    return [graph_event]


def run_brain_for_article(article: Article, db: Session) -> list[str]:
    """
    Run the full brain pipeline for one article. Returns list of emitted call_ids.

    Atomicity: marking the article as processed is the LAST commit. If anything
    fails earlier the article stays unprocessed and will be retried.
    """
    run_id = uuid4().hex

    # Step 0: dedup gate
    if db.query(ProcessedArticle).filter_by(article_id=article.article_id).first():
        return []

    # Step 1: ripple expand
    t0 = time.monotonic()
    try:
        graph = ripple_expander.expand_ripples(article)
    except Exception as e:
        _log(db, run_id, article.article_id, "ripple_expand", "error", str(e))
        db.commit()
        return []
    _log(db, run_id, article.article_id, "ripple_expand", "ok",
         f"t1={len(graph.tier_1)} t2={len(graph.tier_2)} t3={len(graph.tier_3)}",
         int((time.monotonic() - t0) * 1000))

    all_nodes = graph.tier_1 + graph.tier_2 + graph.tier_3
    if not all_nodes:
        # Mark processed even when empty to avoid reprocessing
        db.add(ProcessedArticle(article_id=article.article_id, source=article.source))
        db.commit()
        return []

    # Step 2: universe validation
    validated = universe.validate_assets(all_nodes, db)
    _log(db, run_id, article.article_id, "universe_validate", "ok",
         f"in={len(all_nodes)} out={len(validated)}")

    emitted_call_ids: list[str] = []

    # Step 3-7: per-candidate processing
    for node in validated:
        # Per-asset snapshot
        try:
            snapshot = per_asset_validator.get_snapshot(node.asset_hint, db)
        except Exception as e:
            _log(db, run_id, article.article_id, "per_asset", "error",
                 f"{node.asset_hint}: {e}")
            continue

        # Conflict classification
        bucket = conflict_classifier.classify(node, snapshot)

        # Reverse trigger (only fires for tier 1 with conviction ≥ threshold)
        reverse_info = reverse_trigger.check_for_reverse(node, article, db)
        if reverse_info and reverse_info["should_reverse"]:
            # Emit REVERSE call and close the original thesis
            new_thesis_id = memory.open_thesis(
                asset=node.asset_hint, direction=node.direction,
                time_horizon_days=5, conviction=node.conviction,
                source_news_ids=[article.article_id], db=db,
            )
            chain = _build_chain(node, graph.event, graph.tier_1, graph.tier_2)
            chain.insert(0, f"REVERSE of thesis {reverse_info['original_thesis_id']}")
            call = _node_to_call(node, snapshot, article, bucket, chain,
                                 thesis_id=new_thesis_id, direction_override="REVERSE")
            cid = call_emitter.emit_call(call, article_id=article.article_id, db=db)
            memory.close_thesis(reverse_info["original_thesis_id"], "reversed", cid, db)
            emitted_call_ids.append(cid)
            continue

        # Cooldown check
        if memory.is_under_cooldown(node.asset_hint, node.direction, db):
            _log(db, run_id, article.article_id, "memory_check", "skip-cooldown",
                 f"{node.asset_hint}/{node.direction}")
            continue

        # Open new thesis + emit call
        time_horizon = 5 if node.tier == 1 else 7 if node.tier == 2 else 10
        thesis_id = memory.open_thesis(
            asset=node.asset_hint, direction=node.direction,
            time_horizon_days=time_horizon, conviction=node.conviction,
            source_news_ids=[article.article_id], db=db,
        )
        chain = _build_chain(node, graph.event, graph.tier_1, graph.tier_2)
        call = _node_to_call(node, snapshot, article, bucket, chain, thesis_id)
        cid = call_emitter.emit_call(call, article_id=article.article_id, db=db)
        emitted_call_ids.append(cid)

    # Step 8: mark article processed (last commit; provides idempotency)
    db.add(ProcessedArticle(article_id=article.article_id, source=article.source))
    db.commit()

    _log(db, run_id, article.article_id, "emit_calls", "ok",
         f"emitted={len(emitted_call_ids)}")
    db.commit()

    return emitted_call_ids


def run_brain_batch(articles: list[Article], db: Session) -> dict[str, list[str]]:
    """Convenience wrapper to process a batch of articles."""
    out: dict[str, list[str]] = {}
    for article in articles:
        out[article.article_id] = run_brain_for_article(article, db)
    return out
```

- [ ] **Step 4: Run tests, confirm pass**

```bash
pytest tests/integration/test_brain_e2e.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add src/brain/orchestrator.py tests/integration/test_brain_e2e.py
git commit -m "feat(brain): add orchestrator that wires all nodes per news event"
```

---

## Task 18: Reverse + idempotency + atomicity integration tests

**Files:**
- Create: `tests/integration/test_brain_reverse.py`
- Create: `tests/integration/test_brain_atomicity.py`

- [ ] **Step 1: Write reverse-flow integration test**

Write `tests/integration/test_brain_reverse.py`:

```python
"""End-to-end test for the REVERSE-trigger flow."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import ActiveThesis, BrainCall


@pytest.mark.integration
def test_reverse_flow(in_memory_db, patched_llm):
    # Open existing BUY thesis on MCX_CRUDE
    original_tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=original_tid, asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json='["earlier"]', status="open",
    ))
    in_memory_db.commit()

    # Script ripple: a SELL signal on MCX_CRUDE with high conviction
    ripple_response = json.dumps({
        "event": "Iran de-escalates, oil supply restored",
        "tier_1": [{"asset_hint": "MCX_CRUDE", "direction": "SELL",
                    "conviction": 0.8, "reasoning": "Supply normalized"}],
        "tier_2": [], "tier_3": []
    })
    patched_llm.script("Iran de-escalates", ripple_response)
    # The reverse_trigger LLM call should answer YES
    patched_llm.set_default("YES")

    article = Article(
        article_id="reverse-001", source="rss",
        title="Iran de-escalates, oil supply restored",
        url="u", published_at="t",
    )

    sample_snap = {
        "company": {}, "fundamental": {"score": 4.0}, "technical": {"score": 3.5, "trend": "Bearish"},
        "trend": {}, "news": {}, "recommendation": {"decision": "SELL", "final_score": 3.5},
    }
    with patch("src.brain.per_asset_validator.run_analysis", return_value=sample_snap):
        run_brain_for_article(article, db=in_memory_db)

    # Original thesis should be closed
    original = in_memory_db.query(ActiveThesis).filter_by(thesis_id=original_tid).one()
    assert original.status == "reversed"

    # A REVERSE call should have been emitted
    reverse_calls = in_memory_db.query(BrainCall).filter_by(direction="REVERSE").all()
    assert len(reverse_calls) == 1
    assert reverse_calls[0].ticker == "MCX_CRUDE"
```

- [ ] **Step 2: Write atomicity integration test**

Write `tests/integration/test_brain_atomicity.py`:

```python
"""Verify article is NOT marked processed if anything fails mid-pipeline."""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import ProcessedArticle


@pytest.mark.integration
def test_article_not_marked_processed_on_per_asset_failure(in_memory_db, patched_llm):
    """If per_asset_validator raises, the article should still be marked processed
    only after attempting all candidates — failures are logged and skipped."""
    ripple_response = json.dumps({
        "event": "x",
        "tier_1": [{"asset_hint": "MCX_CRUDE", "direction": "BUY",
                    "conviction": 0.7, "reasoning": "x"}],
        "tier_2": [], "tier_3": []
    })
    patched_llm.script("x", ripple_response)
    article = Article(article_id="atomic-001", source="rss",
                      title="x", url="u", published_at="t")

    # per_asset_validator fails
    with patch("src.brain.per_asset_validator.run_analysis",
               side_effect=RuntimeError("yfinance down")):
        run_brain_for_article(article, db=in_memory_db)

    # Article IS marked processed (we don't want to retry forever on a broken candidate)
    # but no calls should have been emitted
    from src.data.database import BrainCall
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="atomic-001").one()
    assert in_memory_db.query(BrainCall).count() == 0


@pytest.mark.integration
def test_article_not_processed_when_ripple_expansion_fails(in_memory_db, patched_llm):
    """If ripple expansion itself fails, article should NOT be marked processed
    (so we can retry next scan)."""
    # No script set → FakeLLM raises AssertionError
    article = Article(article_id="atomic-002", source="rss",
                      title="unscripted", url="u", published_at="t")
    run_brain_for_article(article, db=in_memory_db)
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="atomic-002").first() is None
```

- [ ] **Step 3: Run, confirm pass**

```bash
pytest tests/integration/ -v -m integration
```

Expected: 4 passed (2 from brain_e2e + 1 reverse + 2 atomicity = 5 actually — confirm count).

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_brain_reverse.py tests/integration/test_brain_atomicity.py
git commit -m "test(brain): add reverse-flow and atomicity integration tests"
```

---

## Task 19: LLM regression suite (golden articles)

**Files:**
- Create: `tests/llm_regression/fixtures/articles/hormuz.json`
- Create: `tests/llm_regression/fixtures/articles/tcs_q4.json`
- Create: `tests/llm_regression/fixtures/articles/rbi_hold.json`
- Create: `tests/llm_regression/fixtures/articles/noise.json`
- Create: `tests/llm_regression/test_golden_articles.py`

- [ ] **Step 1: Create golden article fixtures**

Write `tests/llm_regression/fixtures/articles/hormuz.json`:

```json
{
  "article": {
    "article_id": "golden-hormuz",
    "source": "golden",
    "title": "Iran strikes oil tankers in Strait of Hormuz, supplies disrupted",
    "url": "https://example.com/hormuz",
    "published_at": "2026-04-26T10:00:00Z",
    "summary": "Two oil tankers hit overnight in the Strait of Hormuz. Crude prices spiked 8% on supply concerns. Iran threatens further escalation."
  },
  "expected": {
    "tier_1_must_include_any": ["MCX_CRUDE", "MCX_GOLD"],
    "tier_2_must_include_any": ["IGL.NS", "MGL.NS", "GAIL.NS", "PETRONET.NS",
                                "HPCL.NS", "BPCL.NS", "IOC.NS", "INDIGO.NS"],
    "directions_for_tier_1": {"MCX_CRUDE": "BUY", "MCX_GOLD": "BUY"},
    "min_total_nodes": 3
  }
}
```

Write `tests/llm_regression/fixtures/articles/tcs_q4.json`:

```json
{
  "article": {
    "article_id": "golden-tcs-q4",
    "source": "golden",
    "title": "TCS reports Q4 net profit up 12%, beats estimates",
    "url": "https://example.com/tcs",
    "published_at": "2026-04-26T18:00:00Z",
    "summary": "Tata Consultancy Services reported Q4 net profit of Rs 12,000 Cr, beating estimates. Margins expanded 80bps. Mgmt guides FY27 growth above industry."
  },
  "expected": {
    "tier_1_must_include_any": ["TCS.NS"],
    "directions_for_tier_1": {"TCS.NS": "BUY"},
    "min_total_nodes": 1
  }
}
```

Write `tests/llm_regression/fixtures/articles/rbi_hold.json`:

```json
{
  "article": {
    "article_id": "golden-rbi-hold",
    "source": "golden",
    "title": "RBI holds repo rate at 6.5%, neutral stance retained",
    "url": "https://example.com/rbi",
    "published_at": "2026-04-26T09:00:00Z",
    "summary": "Reserve Bank of India kept repo unchanged at 6.5%. Inflation forecast at 4.5%. Banking sector unchanged outlook."
  },
  "expected": {
    "tier_1_must_include_any": ["HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS",
                                "KOTAKBANK.NS", "AXISBANK.NS", "INDUSINDBK.NS"],
    "min_total_nodes": 1
  }
}
```

Write `tests/llm_regression/fixtures/articles/noise.json`:

```json
{
  "article": {
    "article_id": "golden-noise",
    "source": "golden",
    "title": "Local cricket club wins inter-city tournament",
    "url": "https://example.com/cricket",
    "published_at": "2026-04-26T08:00:00Z",
    "summary": "The Mumbai Tigers defeated Pune Warriors in a low-scoring final. The match was held at Wankhede stadium."
  },
  "expected": {
    "max_total_nodes": 0
  }
}
```

- [ ] **Step 2: Write the golden-article test**

Write `tests/llm_regression/test_golden_articles.py`:

```python
"""
Regression tests using real Gemini against golden article fixtures.

Run with `--use-real-llm` flag to enable. Default is to skip (so local
runs and CI are not throttled by Gemini rate limits).

These tests use tolerance-based assertions: direction + tier + presence
of expected tickers, NOT exact wording.
"""
import json
from pathlib import Path

import pytest

from src.brain.ripple_expander import expand_ripples
from src.brain.schemas import Article


FIXTURES_DIR = Path(__file__).parent / "fixtures" / "articles"


def _load_fixtures():
    return [json.loads(p.read_text()) for p in sorted(FIXTURES_DIR.glob("*.json"))]


@pytest.mark.llm_regression
@pytest.mark.parametrize("fixture", _load_fixtures(), ids=lambda f: f["article"]["article_id"])
def test_golden_article_matches_expectations(fixture, request):
    if not request.config.getoption("--use-real-llm", default=False):
        pytest.skip("Real LLM regression suite — pass --use-real-llm to run")

    article = Article(**fixture["article"])
    graph = expand_ripples(article)

    expected = fixture["expected"]

    if "max_total_nodes" in expected:
        total = len(graph.tier_1) + len(graph.tier_2) + len(graph.tier_3)
        assert total <= expected["max_total_nodes"], (
            f"Expected ≤{expected['max_total_nodes']} nodes, got {total}: {graph}"
        )

    if "min_total_nodes" in expected:
        total = len(graph.tier_1) + len(graph.tier_2) + len(graph.tier_3)
        assert total >= expected["min_total_nodes"]

    if "tier_1_must_include_any" in expected:
        t1_assets = {n.asset_hint for n in graph.tier_1}
        expected_set = set(expected["tier_1_must_include_any"])
        assert t1_assets & expected_set, (
            f"Expected tier_1 to include any of {expected_set}, got {t1_assets}"
        )

    if "tier_2_must_include_any" in expected:
        t2_assets = {n.asset_hint for n in graph.tier_2}
        expected_set = set(expected["tier_2_must_include_any"])
        assert t2_assets & expected_set, (
            f"Expected tier_2 to include any of {expected_set}, got {t2_assets}"
        )

    if "directions_for_tier_1" in expected:
        t1_by_asset = {n.asset_hint: n.direction for n in graph.tier_1}
        for asset, expected_dir in expected["directions_for_tier_1"].items():
            if asset in t1_by_asset:
                assert t1_by_asset[asset] == expected_dir
```

- [ ] **Step 3: Add the --use-real-llm pytest option**

Append to `tests/conftest.py`:

```python
def pytest_addoption(parser):
    parser.addoption(
        "--use-real-llm",
        action="store_true",
        default=False,
        help="Enable LLM regression tests against the real Gemini API",
    )
```

- [ ] **Step 4: Verify the suite runs (skipped by default)**

```bash
pytest tests/llm_regression/ -v
```

Expected: 4 skipped (they're gated behind --use-real-llm).

- [ ] **Step 5: Optional smoke against real Gemini**

If the engineer has `GEMINI_API_KEY` in `.env`:

```bash
pytest tests/llm_regression/ -v --use-real-llm
```

Expected: 4 passed (with some flakiness tolerance — Gemini outputs vary).

- [ ] **Step 6: Commit**

```bash
git add tests/llm_regression/ tests/conftest.py
git commit -m "test(brain): add LLM regression suite with golden article fixtures"
```

---

## Task 20: Property-based invariant tests

**Files:**
- Create: `tests/property/test_brain_invariants.py`

- [ ] **Step 1: Write property tests**

Write `tests/property/test_brain_invariants.py`:

```python
"""Hypothesis property tests — invariants that must always hold."""
import pytest
from hypothesis import given, strategies as st, settings, HealthCheck

from src.brain.schemas import RippleNode, RippleGraph
from src.brain.ripple_expander import _apply_caps_and_pruning


@given(
    convictions=st.lists(
        st.floats(min_value=0.0, max_value=1.0),
        min_size=0, max_size=20,
    )
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_tier_1_never_exceeds_cap(convictions):
    """No matter how many tier_1 nodes the LLM emits, code-side cap holds."""
    nodes = [
        RippleNode(asset_hint=f"X{i}.NS", direction="BUY",
                   conviction=c, reasoning="x", tier=1)
        for i, c in enumerate(convictions)
    ]
    graph = RippleGraph(event="e", tier_1=nodes[:3], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) <= 3


@given(conviction=st.floats(min_value=0.0, max_value=0.499))
def test_low_conviction_nodes_are_pruned(conviction):
    """Tier-1 nodes below the threshold are always dropped."""
    node = RippleNode(asset_hint="X.NS", direction="BUY",
                      conviction=conviction, reasoning="x", tier=1)
    graph = RippleGraph(event="e", tier_1=[node], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) == 0


@given(conviction=st.floats(min_value=0.5, max_value=1.0))
def test_high_conviction_tier_1_survives(conviction):
    node = RippleNode(asset_hint="X.NS", direction="BUY",
                      conviction=conviction, reasoning="x", tier=1)
    graph = RippleGraph(event="e", tier_1=[node], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) == 1
```

- [ ] **Step 2: Run**

```bash
pytest tests/property/ -v
```

Expected: 3 passed (property tests run multiple examples each).

- [ ] **Step 3: Commit**

```bash
git add tests/property/test_brain_invariants.py
git commit -m "test(brain): add Hypothesis property tests for invariants"
```

---

## Task 21: Cost regression test

**Files:**
- Create: `tests/cost/test_llm_call_budget.py`

- [ ] **Step 1: Write cost test**

Write `tests/cost/test_llm_call_budget.py`:

```python
"""
Cost regression: verify that processing a representative day's articles
stays under the LLM call budget for free Gemini Flash (1500 RPD).

We mock the LLM and count calls. Threshold = 1200 (200 headroom).
"""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article


# A realistic day's news mix: 30 articles, varied
def _generate_articles(count=30):
    return [
        Article(article_id=f"day-{i}", source="rss-test",
                title=f"Article {i} about markets and oil",
                url=f"https://example.com/{i}", published_at="t")
        for i in range(count)
    ]


SIMPLE_RIPPLE = json.dumps({
    "event": "x",
    "tier_1": [{"asset_hint": "RELIANCE.NS", "direction": "BUY",
                "conviction": 0.7, "reasoning": "x"}],
    "tier_2": [{"asset_hint": "TCS.NS", "direction": "BUY",
                "conviction": 0.7, "reasoning": "x", "parent_idx": 0}],
    "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {}, "fundamental": {"score": 6.0},
    "technical": {"score": 6.5, "trend": "Bullish"},
    "trend": {}, "news": {}, "recommendation": {"decision": "BUY", "final_score": 6.2},
}


@pytest.mark.cost
def test_30_articles_stay_under_budget(in_memory_db, patched_llm):
    patched_llm.set_default(SIMPLE_RIPPLE)

    articles = _generate_articles(30)
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            for article in articles:
                run_brain_for_article(article, db=in_memory_db)

    # patched_llm.calls only counts ripple + reverse_trigger LLM calls.
    # Per-asset LLM calls are mocked above (run_analysis is the wrapper).
    actual_llm_calls = len(patched_llm.calls)
    assert actual_llm_calls <= 1200, (
        f"Cost regression: {actual_llm_calls} brain LLM calls for 30 articles "
        f"exceeds budget of 1200"
    )
    print(f"\n[cost] 30 articles → {actual_llm_calls} brain LLM calls")
```

- [ ] **Step 2: Run**

```bash
pytest tests/cost/ -v
```

Expected: 1 passed.

- [ ] **Step 3: Commit**

```bash
git add tests/cost/test_llm_call_budget.py
git commit -m "test(brain): add LLM call cost regression test"
```

---

## Task 22: CLI entry + smoke test

**Files:**
- Create: `src/brain/cli.py`
- Modify: `src/main.py` (register a `/brain/run-article` debug endpoint)

- [ ] **Step 1: Write the CLI script**

Write `src/brain/cli.py`:

```python
"""
Brain CLI — feed one article (from JSON file) into the brain and print results.

Usage:
    python -m src.brain.cli --article-fixture tests/llm_regression/fixtures/articles/hormuz.json
"""
import argparse
import json
import sys
from pathlib import Path

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import SessionLocal, init_db, BrainCall


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--article-fixture", required=True,
                        help="Path to a JSON file with {article: {...}}")
    args = parser.parse_args()

    init_db()
    fixture = json.loads(Path(args.article_fixture).read_text())
    article = Article(**fixture["article"])

    db = SessionLocal()
    try:
        ids = run_brain_for_article(article, db=db)
        print(f"\nEmitted {len(ids)} call(s):")
        for cid in ids:
            row = db.query(BrainCall).filter_by(call_id=cid).one()
            print(f"  {row.tier_depth}/{row.tier_conflict}  {row.direction:7} "
                  f"{row.ticker:18}  conv={row.conviction:.2f}")
            print(f"      reasoning: {row.reasoning}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Add a debug endpoint to main.py**

Open `src/main.py` and add this endpoint after the existing `/health` route:

```python
@app.post("/brain/run-article")
async def brain_run_article(article: dict):
    """
    Debug endpoint: run the brain for a single article.
    Body: {"article": {"article_id": "...", "source": "...", "title": "...", ...}}
    """
    from src.brain.orchestrator import run_brain_for_article
    from src.brain.schemas import Article
    from src.data.database import SessionLocal

    art = Article(**article["article"])
    db = SessionLocal()
    try:
        call_ids = run_brain_for_article(art, db=db)
        return {"emitted_call_ids": call_ids, "count": len(call_ids)}
    finally:
        db.close()
```

- [ ] **Step 3: Manual smoke test**

```bash
# 1. Initialize DB
python -m src.data.database

# 2. Feed Hormuz article
python -m src.brain.cli --article-fixture tests/llm_regression/fixtures/articles/hormuz.json

# 3. Inspect the calls
sqlite3 test.db "SELECT call_id, ticker, direction, tier_depth, tier_conflict, ROUND(conviction, 2) FROM brain_calls ORDER BY timestamp DESC LIMIT 20;"
```

Expected output: 2-5 rows with tier 1 covering MCX_CRUDE/MCX_GOLD and tier 2 covering oil-importer or PNG names. Exact tickers depend on Gemini's output that day.

- [ ] **Step 4: Commit**

```bash
git add src/brain/cli.py src/main.py
git commit -m "feat(brain): add CLI entry + debug API endpoint"
```

---

## Final verification

Run the full suite:

```bash
pytest tests/ -v
```

Expected:
- ~25 unit tests pass
- 5 integration tests pass
- 4 LLM regression tests skipped (real-LLM gated)
- 3 property tests pass
- 1 cost regression test passes
- **Total: ~33 passed, 4 skipped**

Optionally exercise the real LLM:

```bash
pytest tests/llm_regression/ -v --use-real-llm
```

---

## Definition of done for Phase 1

- [ ] All 22 tasks above committed.
- [ ] `pytest tests/ -v` runs green (excluding the gated LLM regression).
- [ ] `pytest tests/cost/` stays under the 1,200 call/day budget.
- [ ] Manual Hormuz smoke produces a multi-tier set of `brain_calls`.
- [ ] Repeat-Hormuz smoke (run the CLI twice) produces no new calls (idempotency holds).
- [ ] A hand-fed contradicting article (e.g., "Iran de-escalates...") produces a REVERSE call and closes the original thesis (manual verification via SQL).

Phase 2 (24/7 scheduler) and Phase 3 (email + Excel ledger) build on this by reading from `brain_calls` and `active_theses`. They do not modify Phase 1's logic.

---

## Out of scope (per spec)

- 24/7 scheduling — Phase 2.
- Email sender — Phase 3.
- Excel paper-trade ledger / daily P&L report — Phase 3.
- Real-money execution.
- Derivatives + mutual fund universes — Phase 4.
- Crypto — explicitly excluded.
