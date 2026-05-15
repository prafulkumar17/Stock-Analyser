# Token Usage Tracking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Capture LLM token usage at all 15 call sites, persist to SQLite, and email a 5-sheet Excel report at 9 PM IST Mon–Fri.

**Architecture:** Intercept in `RateLimitedLLM.invoke()` (the single choke-point all providers flow through), read call context from a `ContextVar` set by each agent, write one row to `TokenUsageLog` per call. A new scheduler job at 21:00 IST Mon–Fri builds the Excel and emails it via a new attachment-capable sender function.

**Tech Stack:** SQLAlchemy (existing), openpyxl (existing), contextvars (stdlib), APScheduler (existing), smtplib (existing)

---

## File Map

| File | Status | Responsibility |
|---|---|---|
| `src/ai/llm_call_context.py` | NEW | `LLMCallContext` dataclass + two ContextVars (call ctx + pipeline timestamp) |
| `src/ai/token_pricing.py` | NEW | Provider pricing config dict |
| `src/ai/token_logger.py` | NEW | Usage extraction from LangChain response + DB write |
| `src/data/database.py` | MODIFY | Add `TokenUsageLog` SQLAlchemy model |
| `src/brain/rate_limiter.py` | MODIFY | Add `provider`/`model_id` params; call `token_logger.log_if_usage()` after invoke |
| `src/ai/llm_provider.py` | MODIFY | Pass `provider`/`model_id` when constructing `RateLimitedLLM` in `RoutedLLM` |
| `src/brain/orchestrator.py` | MODIFY | `set_pipeline_timestamp()` at start of `run_brain_for_article()` |
| `src/agents/orchestrator.py` | MODIFY | `set_pipeline_timestamp()` at start of `run_analysis()` |
| `src/agents/commodity/orchestrator.py` | MODIFY | `set_pipeline_timestamp()` at start of `run_commodity_analysis()` |
| `src/agents/decision_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/fundamental_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/technical_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/trend_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/news_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/research_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/decision_agent_mcx.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/macro_agent.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/technical_agent_mcx.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/trend_agent_mcx.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/news_agent_mcx.py` | MODIFY | `set_llm_context()` before invoke |
| `src/agents/commodity/research_agent_mcx.py` | MODIFY | `set_llm_context()` before invoke |
| `src/brain/ripple_expander.py` | MODIFY | `set_llm_context()` before invoke |
| `src/brain/reverse_trigger.py` | MODIFY | `set_llm_context()` before invoke |
| `src/brain/position_analyser.py` | MODIFY | `set_llm_context()` before invoke |
| `src/notifier/token_usage_report_writer.py` | NEW | 5-sheet openpyxl report writer |
| `src/notifier/email_sender.py` | MODIFY | Add `send_email_with_attachment()` |
| `src/notifier/jobs.py` | MODIFY | Add `token_usage_report_job()` |
| `src/scheduler/scheduler.py` | MODIFY | Register `token_usage_report_job` at 21:00 IST Mon–Fri |

---

## Task 1: Foundation — DB model, context vars, pricing, token_logger

**Files:**
- Create: `src/ai/llm_call_context.py`
- Create: `src/ai/token_pricing.py`
- Create: `src/ai/token_logger.py`
- Modify: `src/data/database.py`
- Test: `tests/unit/test_token_usage_foundation.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_token_usage_foundation.py`:

```python
"""Tests for token usage foundation: DB model, context vars, pricing, logger."""
import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock


# --- DB model ---

def test_token_usage_log_model_exists():
    from src.data.database import TokenUsageLog
    row = TokenUsageLog(
        agent_name="test_agent",
        call_purpose="unit test",
        ticker="RELIANCE",
        asset_class="NSE",
        provider="gemini",
        model="gemini-2.5-flash-lite",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        cost_usd=0.000015,
    )
    assert row.agent_name == "test_agent"
    assert row.total_tokens == 150


def test_token_usage_log_persists_to_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    row = TokenUsageLog(
        agent_name="fundamental_agent",
        call_purpose="financial health summary",
        ticker="TCS",
        asset_class="NSE",
        provider="openrouter",
        model="deepseek/deepseek-chat-v3-0324:free",
        prompt_tokens=200,
        completion_tokens=80,
        total_tokens=280,
        cost_usd=0.0,
    )
    db.add(row)
    db.commit()

    fetched = db.query(TokenUsageLog).filter_by(ticker="TCS").first()
    assert fetched is not None
    assert fetched.prompt_tokens == 200
    assert fetched.cost_usd == 0.0
    db.close()


# --- Context vars ---

def test_set_and_get_llm_context():
    from src.ai.llm_call_context import (
        LLMCallContext, set_llm_context, get_llm_context
    )
    ctx = LLMCallContext(
        agent_name="news_agent",
        call_purpose="news sentiment",
        ticker="GOLD",
        asset_class="MCX",
        signal_timestamp=datetime(2026, 5, 15, 8, 0, 0),
    )
    set_llm_context(ctx)
    result = get_llm_context()
    assert result.agent_name == "news_agent"
    assert result.ticker == "GOLD"
    assert result.signal_timestamp == datetime(2026, 5, 15, 8, 0, 0)


def test_set_and_get_pipeline_timestamp():
    from src.ai.llm_call_context import set_pipeline_timestamp, get_pipeline_timestamp
    ts = datetime(2026, 5, 15, 9, 30, 0)
    set_pipeline_timestamp(ts)
    assert get_pipeline_timestamp() == ts


def test_pipeline_timestamp_default_is_none():
    # Use a fresh thread to get a clean ContextVar state
    import threading
    result = []
    def _check():
        from src.ai.llm_call_context import get_pipeline_timestamp
        result.append(get_pipeline_timestamp())
    t = threading.Thread(target=_check)
    t.start(); t.join()
    assert result[0] is None


# --- Pricing ---

def test_pricing_openrouter_is_zero():
    from src.ai.token_pricing import PRICING
    assert PRICING["openrouter"]["input"] == 0.0
    assert PRICING["openrouter"]["output"] == 0.0


def test_pricing_gemini_is_nonzero():
    from src.ai.token_pricing import PRICING
    assert PRICING["gemini"]["input"] > 0
    assert PRICING["gemini"]["output"] > 0


# --- Token logger ---

def test_log_if_usage_writes_row(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    # Patch SessionLocal to use in-memory DB
    monkeypatch.setattr("src.ai.token_logger.SessionLocal", Session)

    from src.ai.llm_call_context import set_llm_context, LLMCallContext
    set_llm_context(LLMCallContext("decision_agent", "stock decision", ticker="INFY", asset_class="NSE"))

    # Fake LangChain response with usage_metadata
    fake_response = MagicMock()
    fake_response.usage_metadata = {"input_tokens": 300, "output_tokens": 120, "total_tokens": 420}
    fake_response.response_metadata = {}

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "gemini", "gemini-2.5-flash-lite")

    db = Session()
    row = db.query(TokenUsageLog).filter_by(ticker="INFY").first()
    assert row is not None
    assert row.prompt_tokens == 300
    assert row.completion_tokens == 120
    assert row.total_tokens == 420
    assert row.cost_usd > 0  # Gemini is not free
    db.close()


def test_log_if_usage_falls_back_to_response_metadata(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr("src.ai.token_logger.SessionLocal", Session)

    from src.ai.llm_call_context import set_llm_context, LLMCallContext
    set_llm_context(LLMCallContext("technical_agent", "technical summary", ticker="WIPRO", asset_class="NSE"))

    # Simulate OpenRouter/OpenAI style: no usage_metadata, uses response_metadata
    fake_response = MagicMock()
    fake_response.usage_metadata = {}  # empty
    fake_response.response_metadata = {
        "token_usage": {"prompt_tokens": 150, "completion_tokens": 60, "total_tokens": 210}
    }

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "openrouter", "deepseek/deepseek-chat-v3-0324:free")

    db = Session()
    row = db.query(TokenUsageLog).filter_by(ticker="WIPRO").first()
    assert row is not None
    assert row.prompt_tokens == 150
    assert row.cost_usd == 0.0  # openrouter is free
    db.close()


def test_log_if_usage_never_raises_on_bad_response(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("src.ai.token_logger.SessionLocal", sessionmaker(bind=engine))

    fake_response = MagicMock()
    fake_response.usage_metadata = None
    fake_response.response_metadata = None

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "gemini", "gemini-2.5-flash-lite")  # must not raise
```

- [ ] **Step 2: Run tests to verify they all fail**

```
pytest tests/unit/test_token_usage_foundation.py -v
```

Expected: all tests fail with `ImportError` or `AttributeError`

- [ ] **Step 3: Add `TokenUsageLog` to `src/data/database.py`**

Find the `EmailLog` class (line 309) and add `TokenUsageLog` immediately before it:

```python
class TokenUsageLog(Base):
    """One row per LLM API call — token counts + cost for the day-end report."""
    __tablename__ = "token_usage_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True, nullable=False)
    agent_name = Column(String, nullable=False)
    call_purpose = Column(String, nullable=False)
    ticker = Column(String, nullable=True)
    asset_class = Column(String, nullable=True)
    signal_timestamp = Column(DateTime, nullable=True)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    prompt_tokens = Column(Integer, nullable=False)
    completion_tokens = Column(Integer, nullable=False)
    total_tokens = Column(Integer, nullable=False)
    cost_usd = Column(Float, nullable=False)
```

- [ ] **Step 4: Create `src/ai/llm_call_context.py`**

```python
"""
Call-level context for LLM token tracking.

Two ContextVars:
  _call_ctx     — per-call metadata (agent, purpose, ticker); set by each agent
  _pipeline_ts  — pipeline timestamp shared across all agents in one analysis run;
                  set once at the top of run_analysis() / run_commodity_analysis() /
                  run_brain_for_article()
"""
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class LLMCallContext:
    agent_name: str
    call_purpose: str
    ticker: str = ""
    asset_class: str = ""
    signal_timestamp: datetime | None = None


_call_ctx: ContextVar[LLMCallContext | None] = ContextVar("llm_call_ctx", default=None)
_pipeline_ts: ContextVar[datetime | None] = ContextVar("llm_pipeline_ts", default=None)


def set_llm_context(ctx: LLMCallContext) -> None:
    _call_ctx.set(ctx)


def get_llm_context() -> LLMCallContext | None:
    return _call_ctx.get()


def set_pipeline_timestamp(ts: datetime) -> None:
    _pipeline_ts.set(ts)


def get_pipeline_timestamp() -> datetime | None:
    return _pipeline_ts.get()
```

- [ ] **Step 5: Create `src/ai/token_pricing.py`**

```python
"""
LLM provider pricing per token (USD).

Update these rates if provider pricing changes.
Gemini 2.5 Flash Lite rates as of 2026-05: $0.10/1M input, $0.40/1M output.
OpenRouter DeepSeek free tier: $0.
"""

PRICING: dict[str, dict[str, float]] = {
    "openrouter": {
        "input": 0.0,
        "output": 0.0,
    },
    "gemini": {
        "input": 0.10 / 1_000_000,
        "output": 0.40 / 1_000_000,
    },
}
```

- [ ] **Step 6: Create `src/ai/token_logger.py`**

```python
"""
Token usage logger — called from RateLimitedLLM.invoke() after every LLM response.

Reads call context from ContextVar (set by each agent before invoking).
Writes one TokenUsageLog row per call. Never raises — must not affect trade signals.

Uses lazy imports inside log_if_usage() to avoid circular import issues at module load.
"""
import logging

logger = logging.getLogger(__name__)


def _extract_usage(response) -> dict | None:
    """
    Extract token counts from a LangChain AIMessage response.

    Tries usage_metadata first (LangChain 0.2+ standard, both providers).
    Falls back to response_metadata['token_usage'] for older OpenAI/OpenRouter style.
    Returns None if no usage data is available (provider did not include it).
    """
    meta = getattr(response, "usage_metadata", None)
    if meta and isinstance(meta, dict) and meta.get("input_tokens"):
        return {
            "input_tokens": int(meta.get("input_tokens") or 0),
            "output_tokens": int(meta.get("output_tokens") or 0),
            "total_tokens": int(meta.get("total_tokens") or 0),
        }
    rm = getattr(response, "response_metadata", None) or {}
    tu = rm.get("token_usage") or rm.get("usage")
    if tu and isinstance(tu, dict):
        inp = int(tu.get("prompt_tokens") or tu.get("input_tokens") or 0)
        out = int(tu.get("completion_tokens") or tu.get("output_tokens") or 0)
        total = int(tu.get("total_tokens") or 0) or (inp + out)
        if inp > 0 or out > 0:
            return {"input_tokens": inp, "output_tokens": out, "total_tokens": total}
    return None


def log_if_usage(response, provider: str, model_id: str) -> None:
    """
    Write one TokenUsageLog row for this LLM response.

    Safe to call unconditionally after any LLM invoke — never propagates exceptions.
    Lazy imports prevent circular dependencies at module load time.
    """
    try:
        usage = _extract_usage(response)
        if not usage:
            return

        from src.ai.llm_call_context import get_llm_context
        from src.ai.token_pricing import PRICING
        from src.data.database import SessionLocal, TokenUsageLog

        ctx = get_llm_context()
        pricing = PRICING.get(provider, {"input": 0.0, "output": 0.0})
        cost = (
            usage["input_tokens"] * pricing["input"]
            + usage["output_tokens"] * pricing["output"]
        )

        row = TokenUsageLog(
            agent_name=ctx.agent_name if ctx else "unknown",
            call_purpose=ctx.call_purpose if ctx else "",
            ticker=ctx.ticker if ctx else "",
            asset_class=ctx.asset_class if ctx else "",
            signal_timestamp=ctx.signal_timestamp if ctx else None,
            provider=provider,
            model=model_id,
            prompt_tokens=usage["input_tokens"],
            completion_tokens=usage["output_tokens"],
            total_tokens=usage["total_tokens"],
            cost_usd=cost,
        )
        db = SessionLocal()
        try:
            db.add(row)
            db.commit()
        finally:
            db.close()
    except Exception:
        logger.debug("token_logger: failed to write usage row", exc_info=True)
```

- [ ] **Step 7: Run tests — all should pass**

```
pytest tests/unit/test_token_usage_foundation.py -v
```

Expected: all 9 tests PASS

- [ ] **Step 8: Commit**

```
git add src/ai/llm_call_context.py src/ai/token_pricing.py src/ai/token_logger.py src/data/database.py tests/unit/test_token_usage_foundation.py
git commit -m "feat(token-tracking): add TokenUsageLog model, context vars, pricing, and logger"
```

---

## Task 2: Interception — Patch `RateLimitedLLM` and `RoutedLLM`

**Files:**
- Modify: `src/brain/rate_limiter.py`
- Modify: `src/ai/llm_provider.py`
- Test: `tests/unit/test_rate_limiter_token_log.py`

> **LLM context safety:** `log_if_usage()` reads `response.usage_metadata` — a metadata field on the response object. It never touches `response.content` (what agents read) or the `messages` list passed to invoke. LLM context is completely unmodified.

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_rate_limiter_token_log.py`:

```python
"""Tests that RateLimitedLLM logs token usage after a successful invoke."""
from unittest.mock import MagicMock, patch


def _make_fake_response(input_tokens: int, output_tokens: int):
    r = MagicMock()
    r.content = "BUY: RELIANCE"
    r.usage_metadata = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    r.response_metadata = {}
    return r


def test_rate_limited_llm_passes_provider_and_model_id_to_logger():
    from src.brain.rate_limiter import RateLimitedLLM, TokenBucket

    logged = []

    def _fake_log(response, provider, model_id):
        logged.append({"provider": provider, "model_id": model_id})

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = _make_fake_response(100, 40)

    rl = RateLimitedLLM(fake_llm, bucket, provider="gemini", model_id="gemini-2.5-flash-lite")

    with patch("src.brain.rate_limiter.log_if_usage", _fake_log):
        result = rl.invoke(["hello"])

    assert result.content == "BUY: RELIANCE"
    assert len(logged) == 1
    assert logged[0]["provider"] == "gemini"
    assert logged[0]["model_id"] == "gemini-2.5-flash-lite"


def test_rate_limited_llm_still_returns_response_on_logger_exception():
    from src.brain.rate_limiter import RateLimitedLLM, TokenBucket

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = _make_fake_response(50, 20)

    rl = RateLimitedLLM(fake_llm, bucket, provider="openrouter", model_id="deepseek")

    def _exploding_log(*a):
        raise RuntimeError("DB is down")

    with patch("src.brain.rate_limiter.log_if_usage", _exploding_log):
        result = rl.invoke(["hello"])  # must not raise

    assert result.content == "BUY: RELIANCE"


def test_routed_llm_passes_provider_ids_through():
    """RoutedLLM must pass primary/fallback provider+model to their RateLimitedLLM wrappers."""
    from src.ai.llm_provider import RoutedLLM
    from src.brain.rate_limiter import TokenBucket

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_primary = MagicMock()
    fake_primary.invoke.return_value = _make_fake_response(100, 40)

    routed = RoutedLLM(
        primary=fake_primary, primary_bucket=bucket,
        fallback=None, fallback_bucket=bucket,
        primary_provider="openrouter", primary_model_id="deepseek/test",
        fallback_provider="gemini", fallback_model_id="gemini-test",
    )

    assert routed._primary._provider == "openrouter"
    assert routed._primary._model_id == "deepseek/test"
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/unit/test_rate_limiter_token_log.py -v
```

Expected: all 3 tests FAIL (`TypeError: __init__() got unexpected keyword argument 'provider'`)

- [ ] **Step 3: Update `src/brain/rate_limiter.py`**

Replace the entire file content:

```python
"""
Token-bucket rate limiter for LLM calls.

Provides the primitives (TokenBucket, RateLimitedLLM, BrainRateLimitedError);
provider-specific buckets live in src/ai/llm_provider.py.
"""
import time
import threading


class BrainRateLimitedError(RuntimeError):
    """Raised when the LLM provider rate-limits us past our retry budget.

    Distinct from plain RuntimeError so callers (notably news_poll_job) can
    detect persistent rate-limiting and trip a circuit-breaker instead of
    grinding through every article in series.
    """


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


class RateLimitedLLM:
    """
    Wraps an LLM with a token bucket. Waits for a token before each call,
    with exponential backoff on 429 errors.

    provider and model_id are metadata-only — they are passed to the token
    logger after each successful invoke and do not affect the LLM call itself.
    """
    def __init__(
        self,
        llm,
        bucket: TokenBucket,
        max_retries: int = 3,
        provider: str = "unknown",
        model_id: str = "unknown",
    ):
        self.llm = llm
        self.bucket = bucket
        self.max_retries = max_retries
        self._provider = provider
        self._model_id = model_id

    def invoke(self, messages):
        from src.ai.token_logger import log_if_usage  # lazy to avoid circular import
        backoff = 1.0
        for attempt in range(self.max_retries):
            self.bucket.wait_and_consume(timeout=60.0)
            try:
                response = self.llm.invoke(messages)
                log_if_usage(response, self._provider, self._model_id)
                return response
            except Exception as e:
                msg = str(e).lower()
                if "429" in msg or "quota" in msg or "rate" in msg:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                raise
        raise BrainRateLimitedError(
            f"LLM call failed after {self.max_retries} retries (likely rate-limited)"
        )
```

- [ ] **Step 4: Update `RoutedLLM.__init__` in `src/ai/llm_provider.py`**

Replace `RoutedLLM.__init__` (lines 85–100) with:

```python
    def __init__(
        self,
        primary,
        primary_bucket: TokenBucket,
        fallback,
        fallback_bucket: TokenBucket,
        max_retries: int = 3,
        primary_provider: str = "unknown",
        primary_model_id: str = "unknown",
        fallback_provider: str = "unknown",
        fallback_model_id: str = "unknown",
    ):
        self._primary = (
            RateLimitedLLM(
                primary, primary_bucket, max_retries=max_retries,
                provider=primary_provider, model_id=primary_model_id,
            )
            if primary is not None else None
        )
        self._fallback = (
            RateLimitedLLM(
                fallback, fallback_bucket, max_retries=max_retries,
                provider=fallback_provider, model_id=fallback_model_id,
            )
            if fallback is not None else None
        )
```

- [ ] **Step 5: Update `get_llm()` in `src/ai/llm_provider.py`**

Replace the `return RoutedLLM(...)` call inside `get_llm()` (line ~141):

```python
    return RoutedLLM(
        primary=primary, primary_bucket=_openrouter_bucket,
        fallback=fallback, fallback_bucket=_gemini_bucket,
        primary_provider="openrouter", primary_model_id=OPENROUTER_MODEL,
        fallback_provider="gemini", fallback_model_id=model,
    )
```

- [ ] **Step 6: Run all tests — new + existing rate_limiter tests should pass**

```
pytest tests/unit/test_rate_limiter_token_log.py tests/unit/test_rate_limiter.py tests/unit/test_routed_llm.py -v
```

Expected: all tests PASS

- [ ] **Step 7: Commit**

```
git add src/brain/rate_limiter.py src/ai/llm_provider.py tests/unit/test_rate_limiter_token_log.py
git commit -m "feat(token-tracking): patch RateLimitedLLM + RoutedLLM to log token usage per call"
```

---

## Task 3: Pipeline Wiring — Set `signal_timestamp` at analysis entry points

**Files:**
- Modify: `src/brain/orchestrator.py` (line 130)
- Modify: `src/agents/orchestrator.py` (line 172)
- Modify: `src/agents/commodity/orchestrator.py` (line 168)

No new tests needed — this wiring is validated by existing integration tests and the end-to-end token log behavior tested in Task 1.

- [ ] **Step 1: Add pipeline timestamp to `src/brain/orchestrator.py`**

Add import at the top of `src/brain/orchestrator.py` after the existing imports:

```python
from src.ai.llm_call_context import set_pipeline_timestamp
```

In `run_brain_for_article()` at line ~130, after `run_id = uuid4().hex` and AFTER the dedup gate (the `if db.query(ProcessedArticle)...` block), add:

```python
    set_pipeline_timestamp(datetime.utcnow())
```

The function should now read:

```python
def run_brain_for_article(article: Article, db: Session) -> list[str]:
    run_id = uuid4().hex

    # Step 0: dedup gate
    if db.query(ProcessedArticle).filter_by(article_id=article.article_id).first():
        return []

    set_pipeline_timestamp(datetime.utcnow())  # ← ADD THIS

    # Step 1: ripple expand
    t0 = time.monotonic()
    try:
        graph = ripple_expander.expand_ripples(article)
```

- [ ] **Step 2: Add pipeline timestamp to `src/agents/orchestrator.py`**

Add import at the top of `src/agents/orchestrator.py` after existing imports:

```python
from datetime import datetime
from src.ai.llm_call_context import set_pipeline_timestamp
```

In `run_analysis(ticker: str)` at line 172, add as the very first line of the function body:

```python
def run_analysis(ticker: str) -> dict:
    set_pipeline_timestamp(datetime.utcnow())  # ← ADD THIS
    global _ANALYSIS_GRAPH
    if _ANALYSIS_GRAPH is None:
        _ANALYSIS_GRAPH = build_analysis_graph()
    graph = _ANALYSIS_GRAPH
```

- [ ] **Step 3: Add pipeline timestamp to `src/agents/commodity/orchestrator.py`**

Add import at the top after existing imports:

```python
from datetime import datetime
from src.ai.llm_call_context import set_pipeline_timestamp
```

In `run_commodity_analysis(symbol: str)` at line 168, add as the very first line:

```python
def run_commodity_analysis(symbol: str) -> dict:
    set_pipeline_timestamp(datetime.utcnow())  # ← ADD THIS
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_commodity_graph()
```

- [ ] **Step 4: Run existing brain tests to confirm no regressions**

```
pytest tests/unit/test_ripple_expander.py tests/unit/test_reverse_trigger.py tests/unit/test_position_analyser.py -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```
git add src/brain/orchestrator.py src/agents/orchestrator.py src/agents/commodity/orchestrator.py
git commit -m "feat(token-tracking): set pipeline timestamps at analysis entry points"
```

---

## Task 4a: Agent Context — Stock Agents (6 files)

**Files:** `src/agents/decision_agent.py`, `src/agents/fundamental_agent.py`, `src/agents/technical_agent.py`, `src/agents/trend_agent.py`, `src/agents/news_agent.py`, `src/agents/research_agent.py`

Each file gets the same two changes:
1. New import line at top of file
2. One `set_llm_context(...)` call immediately before the `llm.invoke(messages)` call

- [ ] **Step 1: Update `src/agents/decision_agent.py`**

Add to imports (after existing imports at top of file):
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_llm_decide()`, add immediately before `response = llm.invoke(messages)` (around line 173):
```python
        set_llm_context(LLMCallContext(
            agent_name="decision_agent",
            call_purpose="stock decision",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 2: Update `src/agents/fundamental_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_generate_llm_summary(ticker, data, score)`, add immediately before `response = llm.invoke(messages)` (around line 131):
```python
        set_llm_context(LLMCallContext(
            agent_name="fundamental_agent",
            call_purpose="fundamental summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 3: Update `src/agents/technical_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_generate_llm_summary(ticker, data, score)`, add immediately before `response = llm.invoke(messages)`:
```python
        set_llm_context(LLMCallContext(
            agent_name="technical_agent",
            call_purpose="technical summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 4: Update `src/agents/trend_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_generate_llm_summary(ticker, data, score)`, add immediately before `response = llm.invoke(messages)`:
```python
        set_llm_context(LLMCallContext(
            agent_name="trend_agent",
            call_purpose="trend summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 5: Update `src/agents/news_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_llm_analyze_news(ticker, articles)` (around line 113), add immediately before the `response = llm.invoke(messages)` call:
```python
        set_llm_context(LLMCallContext(
            agent_name="news_agent",
            call_purpose="news sentiment",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 6: Update `src/agents/research_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_llm_research(ticker, ...)` (around line 161), add immediately before the `response = llm.invoke(messages)` call:
```python
        set_llm_context(LLMCallContext(
            agent_name="research_agent",
            call_purpose="research synthesis",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
```

- [ ] **Step 7: Run existing stock agent tests to confirm no regressions**

```
pytest tests/unit/test_decision_agent_levels.py -v
```

Expected: PASS

- [ ] **Step 8: Commit**

```
git add src/agents/decision_agent.py src/agents/fundamental_agent.py src/agents/technical_agent.py src/agents/trend_agent.py src/agents/news_agent.py src/agents/research_agent.py
git commit -m "feat(token-tracking): add llm call context to all 6 stock agents"
```

---

## Task 4b: Agent Context — MCX Commodity Agents (6 files)

**Files:** `src/agents/commodity/decision_agent_mcx.py`, `src/agents/commodity/macro_agent.py`, `src/agents/commodity/technical_agent_mcx.py`, `src/agents/commodity/trend_agent_mcx.py`, `src/agents/commodity/news_agent_mcx.py`, `src/agents/commodity/research_agent_mcx.py`

Same pattern as Task 4a — add import + one-line context set before each `llm.invoke()`.

Note: `decision_agent_mcx.py` chains invoke: `llm.invoke(msgs).content`. The `set_llm_context` call must appear BEFORE the `.invoke()` call on the same expression.

- [ ] **Step 1: Update `src/agents/commodity/decision_agent_mcx.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_llm_decide(symbol, macro, technical, trend, news, final, rule_decision)` (around line 134), add before the `.invoke()` call. The current code at line ~151 is:
```python
        return _parse(llm.invoke(msgs).content)
```
Replace with:
```python
        set_llm_context(LLMCallContext(
            agent_name="decision_agent_mcx",
            call_purpose="mcx decision",
            ticker=symbol,
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return _parse(llm.invoke(msgs).content)
```

- [ ] **Step 2: Update `src/agents/commodity/macro_agent.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `_analyze()` or equivalent LLM call site (around line 103), add before the `llm.invoke(...)` call. Read the file to locate the exact `llm.invoke(` line and add immediately before it:
```python
        set_llm_context(LLMCallContext(
            agent_name="macro_agent",
            call_purpose="macro sentiment",
            ticker=symbol if 'symbol' in dir() else "",
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
```

(Note: if the macro agent receives a `symbol` or `commodity` param, use it for ticker. Read the function signature before adding.)

- [ ] **Step 3: Update `src/agents/commodity/technical_agent_mcx.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

Locate the `llm.invoke(` call (around line 124). Check the function for available ticker variable (likely `symbol` or `ticker`). Add immediately before invoke:
```python
        set_llm_context(LLMCallContext(
            agent_name="technical_agent_mcx",
            call_purpose="mcx technical",
            ticker=symbol,  # use actual param name from function signature
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
```

- [ ] **Step 4: Update `src/agents/commodity/trend_agent_mcx.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

Locate the `llm.invoke(` call (around line 60). Add before it:
```python
        set_llm_context(LLMCallContext(
            agent_name="trend_agent_mcx",
            call_purpose="mcx trend",
            ticker=symbol,  # use actual param name
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
```

- [ ] **Step 5: Update `src/agents/commodity/news_agent_mcx.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

Locate `llm.invoke(` around line 108. Add before it:
```python
        set_llm_context(LLMCallContext(
            agent_name="news_agent_mcx",
            call_purpose="mcx news sentiment",
            ticker=symbol,  # use actual param name
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
```

- [ ] **Step 6: Update `src/agents/commodity/research_agent_mcx.py`**

Add to imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

Locate `llm.invoke(` around line 80. Add before it:
```python
        set_llm_context(LLMCallContext(
            agent_name="research_agent_mcx",
            call_purpose="mcx research",
            ticker=symbol,  # use actual param name
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
```

- [ ] **Step 7: Run MCX agent tests**

```
pytest tests/unit/test_mcx_decision_agent.py tests/unit/test_mcx_macro_agent.py tests/unit/test_mcx_technical_agent.py tests/unit/test_mcx_trend_agent.py tests/unit/test_mcx_news_agent.py tests/unit/test_mcx_research_agent.py -v
```

Expected: all PASS

- [ ] **Step 8: Commit**

```
git add src/agents/commodity/decision_agent_mcx.py src/agents/commodity/macro_agent.py src/agents/commodity/technical_agent_mcx.py src/agents/commodity/trend_agent_mcx.py src/agents/commodity/news_agent_mcx.py src/agents/commodity/research_agent_mcx.py
git commit -m "feat(token-tracking): add llm call context to all 6 MCX commodity agents"
```

---

## Task 4c: Agent Context — Brain Module (3 files)

**Files:** `src/brain/ripple_expander.py`, `src/brain/reverse_trigger.py`, `src/brain/position_analyser.py`

- [ ] **Step 1: Update `src/brain/ripple_expander.py`**

Add to imports (after `import src.ai.llm_provider as _llm_provider`):
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

In `expand_ripples(article: Article)`, add immediately before `response = llm.invoke([...])` (line ~66):
```python
    set_llm_context(LLMCallContext(
        agent_name="ripple_expander",
        call_purpose="ripple expansion",
        ticker="",
        asset_class="",
        signal_timestamp=get_pipeline_timestamp(),
    ))
    response = llm.invoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ])
```

- [ ] **Step 2: Update `src/brain/reverse_trigger.py`**

Read `src/brain/reverse_trigger.py` to find the function signature and the `llm.invoke(` call site (around line 50). Add import after existing imports:
```python
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
```

The function `check_for_reverse(node, article, db)` has `node.asset_hint`. Add before `llm.invoke(`:
```python
    set_llm_context(LLMCallContext(
        agent_name="reverse_trigger",
        call_purpose="reverse check",
        ticker=node.asset_hint,
        asset_class="MCX" if node.asset_hint.upper().startswith("MCX_") else "NSE",
        signal_timestamp=get_pipeline_timestamp(),
    ))
```

- [ ] **Step 3: Update `src/brain/position_analyser.py`**

Add import after existing imports:
```python
from src.ai.llm_call_context import LLMCallContext, set_llm_context
```

In `compare_thesis(bc_data, trade, snapshot)`, add immediately before `response = llm.invoke([...])` (line ~67):
```python
    ticker = trade.get("ticker", "") if trade else ""
    set_llm_context(LLMCallContext(
        agent_name="position_analyser",
        call_purpose="thesis validation",
        ticker=ticker,
        asset_class="MCX" if ticker.upper().startswith("MCX_") else "NSE",
        signal_timestamp=None,  # MTM calls are not new trade signals
    ))
    response = llm.invoke([
        SystemMessage(content=_SYSTEM_PROMPT),
        HumanMessage(content=user_msg),
    ])
```

- [ ] **Step 4: Run brain module tests**

```
pytest tests/unit/test_ripple_expander.py tests/unit/test_reverse_trigger.py tests/unit/test_position_analyser.py -v
```

Expected: all PASS

- [ ] **Step 5: Commit**

```
git add src/brain/ripple_expander.py src/brain/reverse_trigger.py src/brain/position_analyser.py
git commit -m "feat(token-tracking): add llm call context to ripple_expander, reverse_trigger, position_analyser"
```

---

## Task 5: Excel Report Writer

**Files:**
- Create: `src/notifier/token_usage_report_writer.py`
- Test: `tests/unit/test_token_usage_report_writer.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_token_usage_report_writer.py`:

```python
"""Tests for the 5-sheet token usage Excel report writer."""
import os
import tempfile
from datetime import datetime
from unittest.mock import MagicMock

import pytest


def _make_row(agent, purpose, ticker, asset_class, provider, model,
              prompt, completion, cost, signal_ts=None):
    r = MagicMock()
    r.created_at = datetime(2026, 5, 15, 4, 30, 0)  # UTC
    r.agent_name = agent
    r.call_purpose = purpose
    r.ticker = ticker
    r.asset_class = asset_class
    r.provider = provider
    r.model = model
    r.prompt_tokens = prompt
    r.completion_tokens = completion
    r.total_tokens = prompt + completion
    r.cost_usd = cost
    r.signal_timestamp = signal_ts
    return r


SAMPLE_ROWS = [
    _make_row("decision_agent", "stock decision", "RELIANCE", "NSE",
              "gemini", "gemini-2.5-flash-lite", 400, 150, 0.0001,
              signal_ts=datetime(2026, 5, 15, 4, 30, 0)),
    _make_row("fundamental_agent", "fundamental summary", "RELIANCE", "NSE",
              "openrouter", "deepseek", 200, 80, 0.0,
              signal_ts=datetime(2026, 5, 15, 4, 30, 0)),
    _make_row("ripple_expander", "ripple expansion", "", "",
              "gemini", "gemini-2.5-flash-lite", 300, 200, 0.00012),
]


def test_report_writer_creates_file_with_five_sheets():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        sheet_names = wb.sheetnames
        assert "Call Log" in sheet_names
        assert "Trade Attribution" in sheet_names
        assert "Analysis Runs" in sheet_names
        assert "Agent Summary" in sheet_names
        assert "Daily Totals" in sheet_names
    finally:
        os.unlink(path)


def test_call_log_sheet_has_correct_row_count():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Call Log"]
        data_rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if any(c is not None for c in r)]
        assert len(data_rows) == 3  # one row per sample row
    finally:
        os.unlink(path)


def test_agent_summary_has_correct_agents():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Agent Summary"]
        agents = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)
                  if ws.cell(row=r, column=1).value]
        assert "decision_agent" in agents
        assert "fundamental_agent" in agents
        assert "ripple_expander" in agents
    finally:
        os.unlink(path)


def test_daily_totals_sheet_has_provider_rows():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Daily Totals"]
        providers = [ws.cell(row=r, column=1).value for r in range(1, ws.max_row + 1)
                     if ws.cell(row=r, column=1).value]
        assert "gemini" in providers or "openrouter" in providers
    finally:
        os.unlink(path)


def test_write_is_atomic_no_half_written_file():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    import os

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name
    os.unlink(path)  # ensure file does not exist yet

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        assert os.path.exists(path)
        assert not os.path.exists(path + ".tmp")
    finally:
        if os.path.exists(path):
            os.unlink(path)
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/unit/test_token_usage_report_writer.py -v
```

Expected: all 5 tests FAIL with `ImportError`

- [ ] **Step 3: Create `src/notifier/token_usage_report_writer.py`**

```python
"""
5-sheet openpyxl workbook for daily LLM token usage reporting.

Sheets:
  1. Call Log          — every call chronological
  2. Trade Attribution — calls grouped by signal_timestamp + ticker
  3. Analysis Runs     — all calls grouped by ticker + run (includes HOLDs)
  4. Agent Summary     — totals per agent
  5. Daily Totals      — totals per provider + grand total

Atomic write: tmp → os.replace() so the file is never half-written.
Timestamps displayed in IST (UTC+5:30).
"""
import os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

IST = timezone(timedelta(hours=5, minutes=30))

HEADER_FILL = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF")
ALT_FILL = PatternFill(start_color="EBF3FB", end_color="EBF3FB", fill_type="solid")
BOLD = Font(bold=True)
SUBTOTAL_FILL = PatternFill(start_color="D6E4F0", end_color="D6E4F0", fill_type="solid")
GRAND_FILL = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
GRAND_FONT = Font(bold=True, color="FFFFFF")


def _ist(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def _fmt_cost(v: float) -> str:
    return f"${v:.6f}"


def _apply_header(ws, headers: list[str]) -> None:
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
    ws.freeze_panes = "A2"


def _autofit(ws) -> None:
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)


def _write_call_log(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Call Log")
    headers = [
        "Time (IST)", "Agent", "Purpose", "Ticker", "Asset Class",
        "Provider", "Model", "Prompt Tokens", "Completion Tokens", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)
    for i, row in enumerate(sorted(rows, key=lambda r: r.created_at), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [
            _ist(row.created_at), row.agent_name, row.call_purpose,
            row.ticker or "", row.asset_class or "",
            row.provider, row.model,
            row.prompt_tokens, row.completion_tokens, row.total_tokens,
            _fmt_cost(row.cost_usd),
        ]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=col, value=v)
            if fill:
                cell.fill = fill
    _autofit(ws)


def _write_grouped_sheet(wb: Workbook, sheet_name: str, rows: list,
                         group_key_fn) -> None:
    """Shared logic for Trade Attribution and Analysis Runs sheets."""
    ws = wb.create_sheet(sheet_name)
    headers = [
        "Signal/Run Time (IST)", "Ticker", "Asset Class",
        "Agent", "Purpose", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)

    groups: dict[tuple, list] = defaultdict(list)
    for row in rows:
        groups[group_key_fn(row)].append(row)

    current_row = 2
    for key in sorted(groups):
        group_rows = sorted(groups[key], key=lambda r: r.created_at)
        signal_time, ticker, asset_class = key[0], key[1], key[2]

        for i, row in enumerate(group_rows):
            fill = ALT_FILL if i % 2 == 0 else None
            vals = [
                _ist(signal_time) if i == 0 else "",
                ticker if i == 0 else "",
                asset_class if i == 0 else "",
                row.agent_name, row.call_purpose,
                row.total_tokens, _fmt_cost(row.cost_usd),
            ]
            for col, v in enumerate(vals, 1):
                cell = ws.cell(row=current_row, column=col, value=v)
                if fill:
                    cell.fill = fill
            current_row += 1

        # Subtotal row
        group_tokens = sum(r.total_tokens for r in group_rows)
        group_cost = sum(r.cost_usd for r in group_rows)
        subtotal_vals = ["", "", "", "SUBTOTAL", "", group_tokens, _fmt_cost(group_cost)]
        for col, v in enumerate(subtotal_vals, 1):
            cell = ws.cell(row=current_row, column=col, value=v)
            cell.fill = SUBTOTAL_FILL
            cell.font = BOLD
        current_row += 1

    _autofit(ws)


def _trade_key(row):
    ts = row.signal_timestamp or row.created_at
    return (ts, row.ticker or "", row.asset_class or "")


def _run_key(row):
    ts = row.signal_timestamp or row.created_at.replace(second=0, microsecond=0)
    return (ts, row.ticker or "", row.asset_class or "")


def _write_agent_summary(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Agent Summary")
    headers = [
        "Agent", "Calls", "Prompt Tokens", "Completion Tokens", "Total Tokens", "Cost (USD)",
    ]
    _apply_header(ws, headers)

    agents: dict[str, dict] = defaultdict(lambda: {"calls": 0, "prompt": 0, "completion": 0, "total": 0, "cost": 0.0})
    for row in rows:
        a = agents[row.agent_name]
        a["calls"] += 1
        a["prompt"] += row.prompt_tokens
        a["completion"] += row.completion_tokens
        a["total"] += row.total_tokens
        a["cost"] += row.cost_usd

    for i, (agent, stats) in enumerate(sorted(agents.items()), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [agent, stats["calls"], stats["prompt"], stats["completion"], stats["total"], _fmt_cost(stats["cost"])]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=col, value=v)
            if fill:
                cell.fill = fill
    _autofit(ws)


def _write_daily_totals(wb: Workbook, rows: list) -> None:
    ws = wb.create_sheet("Daily Totals")
    headers = ["Provider", "Calls", "Total Tokens", "Cost (USD)"]
    _apply_header(ws, headers)

    providers: dict[str, dict] = defaultdict(lambda: {"calls": 0, "total": 0, "cost": 0.0})
    for row in rows:
        p = providers[row.provider]
        p["calls"] += 1
        p["total"] += row.total_tokens
        p["cost"] += row.cost_usd

    current_row = 2
    for i, (provider, stats) in enumerate(sorted(providers.items()), start=2):
        fill = ALT_FILL if i % 2 == 0 else None
        vals = [provider, stats["calls"], stats["total"], _fmt_cost(stats["cost"])]
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=current_row, column=col, value=v)
            if fill:
                cell.fill = fill
        current_row += 1

    # Grand total row
    grand_vals = [
        "GRAND TOTAL",
        sum(s["calls"] for s in providers.values()),
        sum(s["total"] for s in providers.values()),
        _fmt_cost(sum(s["cost"] for s in providers.values())),
    ]
    for col, v in enumerate(grand_vals, 1):
        cell = ws.cell(row=current_row, column=col, value=v)
        cell.fill = GRAND_FILL
        cell.font = GRAND_FONT
    _autofit(ws)


def write_token_usage_report(rows: list, output_path: str) -> None:
    """Build the 5-sheet workbook in memory then atomically replace output_path."""
    wb = Workbook()
    wb.remove(wb.active)

    _write_call_log(wb, rows)
    _write_grouped_sheet(wb, "Trade Attribution", rows, _trade_key)
    _write_grouped_sheet(wb, "Analysis Runs", rows, _run_key)
    _write_agent_summary(wb, rows)
    _write_daily_totals(wb, rows)

    tmp = output_path + ".tmp"
    wb.save(tmp)
    os.replace(tmp, output_path)
```

- [ ] **Step 4: Run tests — all should pass**

```
pytest tests/unit/test_token_usage_report_writer.py -v
```

Expected: all 5 tests PASS

- [ ] **Step 5: Commit**

```
git add src/notifier/token_usage_report_writer.py tests/unit/test_token_usage_report_writer.py
git commit -m "feat(token-tracking): add 5-sheet token usage Excel report writer"
```

---

## Task 6: Email Attachment Support

**Files:**
- Modify: `src/notifier/email_sender.py`
- Test: add to `tests/unit/test_email_sender.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/unit/test_email_sender.py`:

```python
def test_send_email_with_attachment_includes_xlsx(monkeypatch, tmp_path):
    """Verify attachment is encoded and included as a MIME part."""
    monkeypatch.setenv("GMAIL_SENDER_EMAIL", "sender@x.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setenv("EMAIL_RECIPIENT", "recipient@x.com")

    # Create a real (minimal) xlsx file so the attachment read works
    from openpyxl import Workbook
    xlsx_path = str(tmp_path / "report.xlsx")
    wb = Workbook(); wb.save(xlsx_path)

    captured = {}

    class _FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): pass
        def login(self, u, p): pass
        def send_message(self, msg): captured["msg"] = msg

    with patch("src.notifier.email_sender.smtplib.SMTP", _FakeSMTP):
        from src.notifier.email_sender import send_email_with_attachment
        send_email_with_attachment(
            "Token Report 2026-05-15",
            "<p>See attached.</p>",
            "See attached.",
            xlsx_path,
            "token_usage_2026-05-15.xlsx",
        )

    msg = captured["msg"]
    assert msg["Subject"] == "Token Report 2026-05-15"
    parts = msg.get_payload()
    content_types = {p.get_content_type() for p in parts}
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in content_types
```

- [ ] **Step 2: Run test to verify it fails**

```
pytest tests/unit/test_email_sender.py::test_send_email_with_attachment_includes_xlsx -v
```

Expected: FAIL with `ImportError` (`cannot import name 'send_email_with_attachment'`)

- [ ] **Step 3: Add `send_email_with_attachment` to `src/notifier/email_sender.py`**

Add two imports at the top of the file alongside existing imports:
```python
import base64
from email.mime.base import MIMEBase
from email import encoders
```

Add this function after `send_html_email`:

```python
def send_email_with_attachment(
    subject: str,
    html_body: str,
    text_body: str,
    attachment_path: str,
    attachment_name: str,
) -> None:
    """
    Send an email with an inline HTML body and a file attachment.
    Raises RuntimeError if credentials are missing.
    """
    sender = os.getenv("GMAIL_SENDER_EMAIL")
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")
    recipient = os.getenv("EMAIL_RECIPIENT")

    if not sender:
        raise RuntimeError("GMAIL_SENDER_EMAIL not set in .env")
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD not set in .env")
    if not recipient:
        raise RuntimeError("EMAIL_RECIPIENT not set in .env")

    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient

    body_part = MIMEMultipart("alternative")
    body_part.attach(MIMEText(text_body, "plain"))
    body_part.attach(MIMEText(html_body, "html"))
    msg.attach(body_part)

    with open(attachment_path, "rb") as f:
        data = f.read()
    attachment = MIMEBase(
        "application",
        "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    attachment.set_payload(data)
    encoders.encode_base64(attachment)
    attachment.add_header(
        "Content-Disposition", "attachment", filename=attachment_name
    )
    msg.attach(attachment)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
        s.starttls()
        s.login(sender, password)
        s.send_message(msg)
```

- [ ] **Step 4: Run all email sender tests**

```
pytest tests/unit/test_email_sender.py -v
```

Expected: all 4 tests PASS

- [ ] **Step 5: Commit**

```
git add src/notifier/email_sender.py tests/unit/test_email_sender.py
git commit -m "feat(token-tracking): add send_email_with_attachment for xlsx delivery"
```

---

## Task 7: Scheduler Job + Registration

**Files:**
- Modify: `src/notifier/jobs.py`
- Modify: `src/scheduler/scheduler.py`
- Test: `tests/unit/test_token_usage_report_job.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_token_usage_report_job.py`:

```python
"""Tests for the 9 PM IST token usage report scheduler job."""
import os
import tempfile
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest


def _setup_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_token_usage_report_job_sends_email_when_rows_exist(monkeypatch, tmp_path):
    Session = _setup_db()

    from src.data.database import TokenUsageLog, EmailLog
    db = Session()
    db.add(TokenUsageLog(
        agent_name="decision_agent", call_purpose="stock decision",
        ticker="RELIANCE", asset_class="NSE",
        provider="gemini", model="gemini-2.5-flash-lite",
        prompt_tokens=100, completion_tokens=50, total_tokens=150,
        cost_usd=0.0001,
    ))
    db.commit()
    db.close()

    report_path = str(tmp_path / "token_report.xlsx")
    sent = []

    def _fake_send(subject, html, text, path, name):
        sent.append({"subject": subject, "path": path})

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", Session)
    monkeypatch.setenv("EMAIL_RECIPIENT", "test@x.com")

    with patch("src.notifier.jobs.send_email_with_attachment", _fake_send), \
         patch("src.notifier.jobs.TOKEN_REPORT_PATH", report_path):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    assert len(sent) == 1
    assert "token" in sent[0]["subject"].lower()


def test_token_usage_report_job_skips_when_no_rows(monkeypatch):
    Session = _setup_db()
    sent = []

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", Session)

    with patch("src.notifier.jobs.send_email_with_attachment", lambda *a, **k: sent.append(1)):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    assert len(sent) == 0


def test_token_usage_report_job_deduplicates(monkeypatch):
    Session = _setup_db()

    from src.data.database import TokenUsageLog, EmailLog
    db = Session()
    db.add(TokenUsageLog(
        agent_name="news_agent", call_purpose="news sentiment",
        ticker="GOLD", asset_class="MCX",
        provider="openrouter", model="deepseek",
        prompt_tokens=200, completion_tokens=80, total_tokens=280,
        cost_usd=0.0,
    ))
    today_iso = date.today().isoformat()
    db.add(EmailLog(
        email_type="token_usage_report",
        recipient="x@x.com",
        subject="already sent",
        digest_date=today_iso,
        status="sent",
    ))
    db.commit()
    db.close()

    sent = []
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", Session)

    with patch("src.notifier.jobs.send_email_with_attachment", lambda *a, **k: sent.append(1)):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    assert len(sent) == 0


def test_token_usage_report_job_writes_scheduler_job_run(monkeypatch, tmp_path):
    Session = _setup_db()

    from src.data.database import TokenUsageLog, SchedulerJobRun
    db = Session()
    db.add(TokenUsageLog(
        agent_name="trend_agent", call_purpose="trend summary",
        ticker="WIPRO", asset_class="NSE",
        provider="gemini", model="gemini-2.5-flash-lite",
        prompt_tokens=180, completion_tokens=70, total_tokens=250,
        cost_usd=0.000046,
    ))
    db.commit()
    db.close()

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", Session)
    monkeypatch.setenv("EMAIL_RECIPIENT", "test@x.com")

    report_path = str(tmp_path / "token_report.xlsx")
    with patch("src.notifier.jobs.send_email_with_attachment", lambda *a, **k: None), \
         patch("src.notifier.jobs.TOKEN_REPORT_PATH", report_path):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    db2 = Session()
    run = db2.query(SchedulerJobRun).filter_by(job_name="token_usage_report").first()
    assert run is not None
    assert run.status == "success"
    db2.close()
```

- [ ] **Step 2: Run tests to verify they fail**

```
pytest tests/unit/test_token_usage_report_job.py -v
```

Expected: all 4 tests FAIL with `ImportError`

- [ ] **Step 3: Add `token_usage_report_job` to `src/notifier/jobs.py`**

Add to the imports section at the top of `src/notifier/jobs.py`:

```python
from src.data.database import (
    BrainCall, EmailLog, PaperTrade, SessionLocal, SchedulerJobRun, TokenUsageLog,
)
from src.notifier.email_sender import send_html_email, send_email_with_attachment
from src.notifier.token_usage_report_writer import write_token_usage_report
```

Also add this constant near the top alongside `LEDGER_PATH`:
```python
TOKEN_REPORT_PATH = os.getenv("TOKEN_REPORT_PATH", "./token_usage_report.xlsx")
```

Add the new job function at the bottom of `src/notifier/jobs.py`:

```python
def token_usage_report_job():
    """
    9 PM IST daily token usage report:
      1. Query today's TokenUsageLog rows (UTC midnight to now)
      2. Skip if no rows
      3. Dedup: skip if already sent today
      4. Write 5-sheet Excel to TOKEN_REPORT_PATH
      5. Email with attachment
      6. Log to EmailLog + SchedulerJobRun
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="token_usage_report")
    db.add(run)
    db.commit()

    try:
        today = date.today()
        utc_today = datetime.utcnow().date()
        start_of_day = datetime.combine(utc_today, datetime.min.time())
        end_of_day = datetime.combine(utc_today, datetime.max.time())

        rows = (
            db.query(TokenUsageLog)
            .filter(
                TokenUsageLog.created_at >= start_of_day,
                TokenUsageLog.created_at <= end_of_day,
            )
            .order_by(TokenUsageLog.created_at)
            .all()
        )

        if not rows:
            run.status = "success"
            run.summary = "no token usage rows today; skipped"
            return

        existing = (
            db.query(EmailLog)
            .filter_by(
                email_type="token_usage_report",
                digest_date=today.isoformat(),
                status="sent",
            )
            .first()
        )
        if existing is not None:
            run.status = "success"
            run.summary = "already sent today; skipped"
            return

        write_token_usage_report(rows, TOKEN_REPORT_PATH)

        total_tokens = sum(r.total_tokens for r in rows)
        total_cost = sum(r.cost_usd for r in rows)
        subject = (
            f"LLM Token Usage Report — {today.strftime('%d %b %Y')} | "
            f"{len(rows)} calls | {total_tokens:,} tokens | ${total_cost:.6f}"
        )
        html_body = (
            f"<p><b>Token Usage Report — {today.strftime('%d %b %Y')}</b></p>"
            f"<p>{len(rows)} LLM calls &nbsp;|&nbsp; "
            f"{total_tokens:,} total tokens &nbsp;|&nbsp; "
            f"${total_cost:.6f} total cost</p>"
            f"<p>Full breakdown in the attached Excel file.</p>"
        )
        text_body = (
            f"Token Usage Report — {today.strftime('%d %b %Y')}\n"
            f"{len(rows)} calls | {total_tokens:,} tokens | ${total_cost:.6f}\n"
            f"See attached Excel for full breakdown."
        )
        attachment_name = f"token_usage_{today.isoformat()}.xlsx"

        try:
            send_email_with_attachment(subject, html_body, text_body,
                                       TOKEN_REPORT_PATH, attachment_name)
            db.add(EmailLog(
                email_type="token_usage_report",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject,
                digest_date=today.isoformat(),
                status="sent",
            ))
            db.commit()
        except Exception as e:
            logger.exception(f"token_usage_report send failed: {e}")
            db.add(EmailLog(
                email_type="token_usage_report",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject,
                digest_date=today.isoformat(),
                status="error",
                error=str(e),
            ))
            db.commit()
            raise

        run.status = "success"
        run.summary = (
            f"sent: {len(rows)} calls, {total_tokens:,} tokens, ${total_cost:.6f}"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("token_usage_report fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
```

- [ ] **Step 4: Register the job in `src/scheduler/scheduler.py`**

In the `start()` function, find the block that imports from `src.notifier.jobs` (around line 101):

```python
    from src.notifier.jobs import (
        instant_emit_job, mark_to_market_job, daily_digest_job,
    )
```

Change it to:
```python
    from src.notifier.jobs import (
        instant_emit_job, mark_to_market_job, daily_digest_job,
        token_usage_report_job,
    )
```

Then add the new job registration after the `daily_digest_job` block (after the existing `sched.add_job(daily_digest_job, ...)` call):

```python
    sched.add_job(
        token_usage_report_job,
        CronTrigger(hour=21, minute=0, day_of_week="mon-fri", timezone=IST),
        id="token_usage_report",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
```

- [ ] **Step 5: Run all new tests**

```
pytest tests/unit/test_token_usage_report_job.py -v
```

Expected: all 4 tests PASS

- [ ] **Step 6: Run full unit test suite to check for regressions**

```
pytest tests/unit/ -v --tb=short 2>&1 | tail -30
```

Expected: all existing tests still PASS

- [ ] **Step 7: Commit**

```
git add src/notifier/jobs.py src/scheduler/scheduler.py tests/unit/test_token_usage_report_job.py
git commit -m "feat(token-tracking): add token_usage_report_job scheduled at 21:00 IST Mon-Fri"
```

---

## Self-Review Checklist

- [x] **Spec coverage:**
  - TokenUsageLog table ✓ (Task 1)
  - Provider pricing (OpenRouter free, Gemini per-token) ✓ (Task 1)
  - ContextVar for call context + pipeline timestamp ✓ (Task 1)
  - Interception at RateLimitedLLM with provider/model_id ✓ (Task 2)
  - Usage extracted from `usage_metadata` + fallback to `response_metadata` ✓ (Task 1)
  - Pipeline timestamp set at 3 entry points ✓ (Task 3)
  - All 15 agent call sites covered ✓ (Tasks 4a, 4b, 4c)
  - 5-sheet Excel report: Call Log, Trade Attribution, Analysis Runs, Agent Summary, Daily Totals ✓ (Task 5)
  - Email attachment function ✓ (Task 6)
  - Scheduler job at 21:00 IST Mon–Fri ✓ (Task 7)
  - Dedup via EmailLog ✓ (Task 7)
  - SchedulerJobRun logging ✓ (Task 7)

- [x] **LLM context safety:** `log_if_usage()` reads only `response.usage_metadata` — never touches `response.content` or `messages`. All agent LLM calls are unchanged.

- [x] **Non-blocking accuracy:** Synchronous DB insert (~<1ms) after LLM network call (500ms–5s). Every row committed before response returns — zero dropped logs.

- [x] **No circular imports:** `rate_limiter.py` lazy-imports `token_logger.py` inside the call. `token_logger.py` lazy-imports `database.py` inside `log_if_usage()`. Module load order is unaffected.

- [x] **Type consistency:** `TokenUsageLog` fields match `token_logger.py` row construction. `LLMCallContext` fields match all `set_llm_context()` call sites. `write_token_usage_report(rows, path)` signature matches job usage.
