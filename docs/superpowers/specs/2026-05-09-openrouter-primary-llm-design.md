# OpenRouter as Primary LLM, Gemini as Fallback — Design

**Date:** 2026-05-09
**Status:** Approved (pending implementation)
**Owner:** prafulkumar17

## 1. Problem

`gemini-2.5-flash-lite` (~1500 RPD on the free tier) is exhausting too quickly under
the brain pipeline's per-article load. Symptoms in production logs:

- `BrainRateLimitedError` trips the news-poll circuit-breaker after 5 consecutive
  rate-limited articles (`src/brain/orchestrator.py:140`, `src/scheduler/jobs.py:69`).
- The same articles get re-attempted on every poll, re-tripping the breaker.

We want to shift the primary LLM workload to OpenRouter (DeepSeek V3 free tier) and
keep Gemini in reserve as a fallback for when OpenRouter fails for any reason.

## 2. Goals

1. Route all LLM calls in `src/ai/llm_provider.get_llm()` to OpenRouter first.
2. On **any** exception from OpenRouter (rate limit, network, 5xx, malformed
   response object), fall back to Gemini for the same call.
3. Keep per-provider rate-limiting independent — OpenRouter's bucket should not
   throttle Gemini calls and vice versa.
4. Preserve the existing `BrainRateLimitedError` contract so the orchestrator
   and scheduler circuit-breakers continue to function.
5. Keep the call-site API of `get_llm()` / `get_llm_for_reasoning` /
   `get_llm_for_summarization` unchanged.

## 3. Non-goals

- **Bad-JSON triggers fallback.** If OpenRouter returns successfully but the
  caller's JSON parser rejects the body, no fallback fires. That parse error
  happens downstream of the LLM wrapper. A JSON-validating retry layer is a
  separate, future feature.
- **Per-call provider override.** Callers cannot ask for "Gemini only" or
  "OpenRouter only" on a specific call.
- **Cost / token telemetry.** Not in scope.
- **Streaming.** No call site streams today.

## 4. Architecture

The change is contained in two files plus three small call-site edits.

```
┌──────────────────────────────────────────────────────────┐
│ src/ai/llm_provider.py        (OWNS PROVIDER POLICY)     │
│   ─ _openrouter_bucket   (TokenBucket, default 18 RPM)   │
│   ─ _gemini_bucket       (TokenBucket, default 25 RPM)   │
│   ─ _build_openrouter_llm(temperature) → ChatOpenAI      │
│   ─ _build_gemini_llm(model, temperature) → existing     │
│   ─ class RoutedLLM:                                     │
│        primary  + primary_bucket                         │
│        fallback + fallback_bucket                        │
│        .invoke()  → primary path; on Exception →         │
│                     fallback path; both fail →           │
│                     BrainRateLimitedError                │
│   ─ get_llm(...) → RoutedLLM (signature unchanged)       │
└──────────────────────────────────────────────────────────┘
                              │
                              │ uses primitives from
                              ▼
┌──────────────────────────────────────────────────────────┐
│ src/brain/rate_limiter.py    (PRIMITIVES ONLY)           │
│   ─ TokenBucket            (unchanged)                   │
│   ─ RateLimitedLLM         (unchanged — used internally  │
│                             by RoutedLLM, one per        │
│                             provider, to reuse the       │
│                             retry-on-429 backoff loop)   │
│   ─ BrainRateLimitedError  (unchanged)                   │
│   ─ flash_bucket           (REMOVED — moved to provider) │
│   ─ flash_lite_bucket      (REMOVED — moved to provider) │
└──────────────────────────────────────────────────────────┘
```

### 4.1 `RoutedLLM`

```python
class RoutedLLM:
    def __init__(self, primary, primary_bucket, fallback, fallback_bucket,
                 max_retries=3):
        self._primary  = RateLimitedLLM(primary,  primary_bucket,
                                        max_retries=max_retries) \
                         if primary  is not None else None
        self._fallback = RateLimitedLLM(fallback, fallback_bucket,
                                        max_retries=max_retries) \
                         if fallback is not None else None

    def invoke(self, messages):
        primary_err = None
        if self._primary is not None:
            try:
                return self._primary.invoke(messages)
            except Exception as e:
                primary_err = e
                logger.warning("[llm_provider] OpenRouter failed (%s); "
                               "falling back to Gemini", e)
        if self._fallback is not None:
            return self._fallback.invoke(messages)
        # Both providers unavailable
        raise BrainRateLimitedError(
            f"No LLM provider available. Primary error: {primary_err}"
        )
```

The composition over `RateLimitedLLM` is deliberate: each provider keeps its
own retry-on-429 loop, its own backoff, and its own bucket. `RoutedLLM` only
adds the cross-provider failover decision.

### 4.2 Provider construction

```python
def _build_openrouter_llm(temperature: float):
    if not OPENROUTER_API_KEY:
        return None
    return ChatOpenAI(  # langchain_community.chat_models.ChatOpenAI
        model=OPENROUTER_MODEL,
        openai_api_key=OPENROUTER_API_KEY,
        openai_api_base=OPENROUTER_BASE_URL,
        temperature=temperature,
    )

def _build_gemini_llm(model: str, temperature: float):
    if not GEMINI_API_KEY:
        return None
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=GEMINI_API_KEY,
        temperature=temperature,
        convert_system_message_to_human=True,
    )
```

### 4.3 Public factory

```python
def get_llm(model: str = "gemini-2.5-flash-lite", temperature: float = 0.3):
    primary  = _build_openrouter_llm(temperature)
    fallback = _build_gemini_llm(model, temperature)
    if primary is None and fallback is None:
        raise ValueError(
            "No LLM API key configured. Set OPENROUTER_API_KEY and/or "
            "GEMINI_API_KEY in .env"
        )
    return RoutedLLM(
        primary=primary,        primary_bucket=_openrouter_bucket,
        fallback=fallback,      fallback_bucket=_gemini_bucket,
    )
```

The `model` parameter on `get_llm()` continues to refer to the **Gemini** model
name (since OpenRouter has its own model id from `OPENROUTER_MODEL`). This
preserves the existing call-site contract and lets a future tuning pass select
which Gemini model is used as the fallback without touching call sites.

`get_llm_for_reasoning` and `get_llm_for_summarization` keep their existing
signatures and only differ in `temperature`.

## 5. Configuration

### 5.1 New environment variables (`.env.example`)

```
# === OpenRouter (primary LLM) ===
# Sign up at https://openrouter.ai/ — free tier available.
OPENROUTER_API_KEY=
OPENROUTER_MODEL=deepseek/deepseek-chat-v3-0324:free
# Optional: override the API base if needed.
# OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
# Optional: per-provider rate-limit pacing (requests per minute).
# OPENROUTER_RPM=18
# GEMINI_RPM=25
```

`GEMINI_API_KEY` already exists in `.env.example` and stays as-is — it is now
the fallback key.

### 5.2 Behaviour by key presence

| `OPENROUTER_API_KEY` | `GEMINI_API_KEY` | Result |
|---|---|---|
| set | set | OpenRouter primary, Gemini fallback (**target state**). |
| set | empty | OpenRouter only. Failures after retries → raise `BrainRateLimitedError`. |
| empty | set | Gemini only. Identical to today's behaviour — clean rollback path. |
| empty | empty | `get_llm()` raises `ValueError` at construction (preserved). |

The `OPENROUTER_API_KEY=empty` row is the **rollback escape hatch**: if anything
goes wrong with the OpenRouter integration in production, deleting the key from
`.env` fully reverts behaviour without a code change.

## 6. Rate-limit budgets

The two buckets are sized for free-tier limits and are env-overridable.

| Bucket | Default RPM | Source |
|---|---|---|
| `_openrouter_bucket` | 18 | DeepSeek V3 free tier on OpenRouter (≈20 RPM, paced 10% under). Override with `OPENROUTER_RPM`. |
| `_gemini_bucket` | 25 | Matches today's `flash_lite_bucket` for `gemini-2.5-flash-lite`. Override with `GEMINI_RPM`. |

When OpenRouter rate-limits, the primary path's `RateLimitedLLM` exhausts its
own retry budget and raises `BrainRateLimitedError` — `RoutedLLM` catches that
(it's an `Exception` subclass) and proceeds to the Gemini path. Net effect: a
sustained OpenRouter outage drains both buckets in turn, and the orchestrator
circuit-breaker only trips when **both** providers are exhausted.

## 7. Call-site changes

Three brain files currently double-wrap with `RateLimitedLLM` since the buckets
lived in `brain/rate_limiter.py`. With the buckets now owned by
`llm_provider.py` and applied internally inside `RoutedLLM`, the outer wraps
become redundant and are removed.

**`src/brain/ripple_expander.py`** (lines 14, 57)
```diff
- from src.brain.rate_limiter import RateLimitedLLM, flash_bucket
  ...
- llm = RateLimitedLLM(_llm_provider.get_llm(), flash_bucket)
+ llm = _llm_provider.get_llm()
```

**`src/brain/reverse_trigger.py`** (lines 14, 51)
```diff
- from src.brain.rate_limiter import RateLimitedLLM, flash_lite_bucket
  ...
- llm = RateLimitedLLM(_llm_provider.get_llm(), flash_lite_bucket)
+ llm = _llm_provider.get_llm()
```

**`src/brain/position_analyser.py`** (lines 17, 67)
```diff
- from src.brain.rate_limiter import RateLimitedLLM, flash_bucket
  ...
- llm = RateLimitedLLM(_llm_provider.get_llm(), flash_bucket)
+ llm = _llm_provider.get_llm()
```

No other behaviour change at call sites.

## 8. Data flow per `.invoke()`

```
caller.invoke(messages)
   │
   ├─ RoutedLLM.invoke
   │     │
   │     ├─ if primary present:
   │     │     wait for openrouter_bucket token (60s timeout)
   │     │     try OpenRouter.invoke()  with 3× retry on 429/quota
   │     │       success → return
   │     │       all retries fail OR non-rate exception → log + fall through
   │     │
   │     ├─ if fallback present:
   │     │     wait for gemini_bucket token (60s timeout)
   │     │     try Gemini.invoke()  with 3× retry on 429/quota
   │     │       success → return
   │     │       all retries fail → raise BrainRateLimitedError
   │     │
   │     └─ if neither present: raise BrainRateLimitedError
   │
   └─ caller receives LangChain message OR BrainRateLimitedError
```

Existing circuit-breaker contracts:

- `src/brain/orchestrator.py:140` — `except BrainRateLimitedError` ✅ preserved.
- `src/scheduler/jobs.py:69` — `except BrainRateLimitedError` ✅ preserved.

## 9. Error handling matrix

| Source | Behaviour |
|---|---|
| OpenRouter HTTP 429 / quota | `RateLimitedLLM` retries with backoff, then raises `BrainRateLimitedError` → falls back to Gemini. |
| OpenRouter HTTP 5xx | `RateLimitedLLM`'s exception path raises → falls back to Gemini. |
| OpenRouter network error / timeout | Same as 5xx → falls back to Gemini. |
| OpenRouter returns malformed string content | LLM wrapper sees a successful invocation and returns the string. Caller's JSON parser raises. **Not retried** (out of scope). |
| Gemini HTTP 429 | Same retry-then-raise — final raise escapes as `BrainRateLimitedError` and trips the circuit breaker. |
| Both providers' keys missing | `get_llm()` raises `ValueError` at construction (today's behaviour). |

## 10. Testing

### 10.1 New tests — `tests/unit/test_routed_llm.py`

Use a fake LLM with a scripted `.invoke()` to avoid real HTTP traffic.

| Test | Setup | Assertion |
|---|---|---|
| `primary_succeeds_fallback_not_called` | primary returns msg; fallback raises if called | returns primary's msg; fallback `.invoke` call count == 0 |
| `primary_raises_fallback_returns` | primary raises generic `Exception`; fallback returns msg | returns fallback's msg |
| `both_fail_raises_brain_rate_limited` | primary raises; fallback raises | `BrainRateLimitedError` raised |
| `missing_primary_uses_fallback_only` | constructed with `primary=None`, fallback present | calls fallback directly; success returned |
| `missing_both_raises` | both `None` | `BrainRateLimitedError` raised |

### 10.2 Updated tests

- `tests/unit/test_rate_limiter.py` — drop any references to the removed
  `flash_bucket` / `flash_lite_bucket` module attributes (if asserted).
- Existing brain tests (`test_ripple_expander.py`, `test_reverse_trigger.py`,
  `test_position_analyser.py`) monkeypatch `get_llm` and remain green.

### 10.3 Manual smoke test

After deployment:

1. Set both `OPENROUTER_API_KEY` and `GEMINI_API_KEY`.
2. Run `python -m src.brain.cli` with a sample article.
3. Verify a successful ripple expansion (no Gemini network log).
4. Temporarily set `OPENROUTER_API_KEY` to a known-bad value.
5. Re-run — expect a single warning log `[llm_provider] OpenRouter failed ...`
   and a successful Gemini-served response.

## 11. Rollout

1. Implement and merge.
2. User adds `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` to local `.env`
   *(already done as of 2026-05-09)*.
3. Restart the FastAPI server / scheduler. No DB migration required.
4. Watch `news_poll_job` summaries for a sustained drop in
   `BrainRateLimitedError` circuit breaks.

## 12. Rollback

Delete `OPENROUTER_API_KEY` from `.env` and restart. `RoutedLLM` then routes all
calls through Gemini exclusively — identical to pre-change behaviour. No code
revert needed.

## 13. Open questions / future work

- **Bad-JSON-from-OpenRouter triggers Gemini retry.** Deferred. Would require
  a parse-validating wrapper at each caller (`ripple_expander`, `reverse_trigger`,
  `position_analyser`) that raises a recognised exception, which `RoutedLLM` (or
  a new wrapper) interprets as "primary failed, try fallback".
- **Cost / token metering.** OpenRouter exposes `usage` in responses. Could
  extend `EmailLog` / `SchedulerJobRun` schemas to record per-job spend.
- **Provider-specific model selection.** Currently the Gemini fallback uses
  whatever `model` the caller passes; the OpenRouter primary is fixed by env
  var. If we want per-call model choice on OpenRouter too, add an
  `openrouter_model` parameter to `get_llm()`.
