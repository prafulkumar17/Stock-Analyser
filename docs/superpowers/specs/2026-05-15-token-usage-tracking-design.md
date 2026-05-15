# Token Usage Tracking & Day-End Excel Report

**Date:** 2026-05-15
**Branch:** belting
**Status:** Approved — ready for implementation

---

## Problem

The system makes LLM API calls across 15 call sites in 11 files. No token usage is captured anywhere. There is no visibility into how many tokens each agent consumes, which trades are most expensive to analyze, or what the daily cost is across OpenRouter and Gemini.

---

## Goals

1. Capture prompt tokens, completion tokens, and cost (USD) for every LLM call.
2. Attribute each call to: the agent that made it, the ticker being analyzed, and the signal timestamp that groups it to a trade.
3. Produce a day-end Excel report (9 PM IST, Mon–Fri) with per-call, per-trade, per-run, per-agent, and daily-total views.
4. Deliver via email attachment to the same recipients as existing reports.
5. Zero impact on trade signal latency — logging is synchronous but sub-millisecond (local SQLite insert).

---

## LLM Call Sites (15 total)

| Agent | File | Function | Model Type | Purpose |
|---|---|---|---|---|
| decision_agent | `src/agents/decision_agent.py:128` | `_llm_decide` | reasoning | Stock BUY/HOLD/SELL decision |
| fundamental_agent | `src/agents/fundamental_agent.py:115` | `_generate_llm_summary` | general | Financial health summary |
| technical_agent | `src/agents/technical_agent.py:115` | `_generate_llm_summary` | general | Technical analysis summary |
| trend_agent | `src/agents/trend_agent.py:53` | `_generate_llm_summary` | general | Long-term trend summary |
| news_agent | `src/agents/news_agent.py:113` | `_llm_analyze_news` | summarization | News sentiment analysis |
| research_agent | `src/agents/research_agent.py:161` | `_llm_research` | general | Research synthesis |
| decision_agent_mcx | `src/agents/commodity/decision_agent_mcx.py:139` | `_llm_decide` | reasoning | MCX BUY/HOLD/SELL decision |
| macro_agent | `src/agents/commodity/macro_agent.py:103` | `_analyze` | general | Commodity macro sentiment |
| technical_agent_mcx | `src/agents/commodity/technical_agent_mcx.py:124` | _(inline)_ | general | MCX technical analysis |
| trend_agent_mcx | `src/agents/commodity/trend_agent_mcx.py:60` | _(inline)_ | general | MCX trend analysis |
| news_agent_mcx | `src/agents/commodity/news_agent_mcx.py:108` | `_analyze` | summarization | MCX news sentiment |
| research_agent_mcx | `src/agents/commodity/research_agent_mcx.py:80` | `_analyze` | general | MCX research synthesis |
| ripple_expander | `src/brain/ripple_expander.py:56` | `expand_ripples` | general | 3-tier ripple graph expansion |
| reverse_trigger | `src/brain/reverse_trigger.py:50` | `check_for_reverse` | general | Thesis contradiction detection |
| position_analyser | `src/brain/position_analyser.py:66` | `compare_thesis` | general | Position thesis validation |

---

## Architecture

### 1. Database — `TokenUsageLog` table

Added to `src/data/database.py` as a SQLAlchemy model. Created automatically by `init_db()` on next startup via `Base.metadata.create_all(engine)`.

```
TokenUsageLog
├── id               INTEGER PK AUTOINCREMENT
├── created_at       DATETIME NOT NULL  (UTC, indexed)
├── agent_name       TEXT NOT NULL      e.g. "decision_agent", "ripple_expander"
├── call_purpose     TEXT NOT NULL      e.g. "stock decision", "news ripple expansion"
├── ticker           TEXT               nullable — e.g. "GOLD", "RELIANCE"
├── asset_class      TEXT               nullable — "NSE" | "MCX"
├── signal_timestamp DATETIME           nullable — groups calls to a trade signal
├── provider         TEXT NOT NULL      "openrouter" | "gemini"
├── model            TEXT NOT NULL      full model ID string
├── prompt_tokens    INTEGER NOT NULL
├── completion_tokens INTEGER NOT NULL
├── total_tokens     INTEGER NOT NULL
└── cost_usd         REAL NOT NULL      computed at write time
```

### 2. Call Context — `src/ai/llm_call_context.py` (new)

A `contextvars.ContextVar` carries call metadata from the agent down to the LLM wrapper without threading issues and without modifying function signatures.

```python
@dataclass
class LLMCallContext:
    agent_name: str
    call_purpose: str
    ticker: str = ""
    asset_class: str = ""
    signal_timestamp: datetime | None = None

_ctx: ContextVar[LLMCallContext | None] = ContextVar("llm_call_context", default=None)

def set_llm_context(ctx: LLMCallContext) -> None: ...
def get_llm_context() -> LLMCallContext | None: ...
```

Each of the 15 agent call sites adds **one line** before invoking the LLM:
```python
set_llm_context(LLMCallContext("decision_agent", "stock decision", ticker=ticker, asset_class="NSE", signal_timestamp=signal_ts))
```

The `signal_timestamp` is set at the top of each ticker's analysis pipeline and propagates automatically to all sub-agent calls via contextvars, grouping them to the same trade signal.

### 3. Pricing Config — `src/ai/token_pricing.py` (new)

```python
PRICING: dict[str, dict[str, float]] = {
    "openrouter": {"input": 0.0,               "output": 0.0},
    "gemini":     {"input": 0.10 / 1_000_000,  "output": 0.40 / 1_000_000},
}
```

Provider key matches `self._provider` on `RateLimitedLLM`. Easy to update if pricing changes.

### 4. Interception — `src/brain/rate_limiter.py`

After `response = self._llm.invoke(...)`, extract `response.usage_metadata` (LangChain standard field, supported by both `ChatOpenAI` for OpenRouter and `ChatGoogleGenerativeAI` for Gemini):

```python
usage = getattr(response, "usage_metadata", None)
if usage:
    ctx = get_llm_context()
    pricing = PRICING.get(self._provider, {"input": 0.0, "output": 0.0})
    cost = (usage["input_tokens"] * pricing["input"]
          + usage["output_tokens"] * pricing["output"])
    with get_db_session() as db:
        db.add(TokenUsageLog(
            agent_name       = ctx.agent_name if ctx else "unknown",
            call_purpose     = ctx.call_purpose if ctx else "",
            ticker           = ctx.ticker if ctx else "",
            asset_class      = ctx.asset_class if ctx else "",
            signal_timestamp = ctx.signal_timestamp if ctx else None,
            provider         = self._provider,
            model            = self._model_id,
            prompt_tokens    = usage["input_tokens"],
            completion_tokens= usage["output_tokens"],
            total_tokens     = usage["total_tokens"],
            cost_usd         = cost,
        ))
        db.commit()
```

Wrapped in try/except so a DB error never raises into the calling agent.

**Non-blocking note:** Synchronous by design. A local SQLite insert is < 1ms vs. LLM network call of 500ms–5s. Synchronous guarantees every row is committed before the call returns — no dropped logs.

### 5. Excel Report — `src/notifier/token_usage_report_writer.py` (new)

Follows the `openpyxl` pattern of `src/notifier/ledger_writer.py`. Writes to a temp file then atomically replaces, same as the ledger.

**Sheet 1 — "Call Log"**
Every individual LLM call for today, sorted chronologically.
Columns: Time (IST) | Agent | Purpose | Ticker | Asset Class | Provider | Model | Prompt Tokens | Completion Tokens | Total Tokens | Cost (USD)

**Sheet 2 — "Trade Attribution"**
Calls grouped by `signal_timestamp` → `ticker`. One header block per trade signal, sub-rows for each agent call. Bold subtotal row per trade.
Columns: Signal Time | Ticker | Asset Class | Agent | Purpose | Total Tokens | Cost (USD)

**Sheet 3 — "Analysis Runs"**
All analysis runs grouped by `ticker` + run time, including HOLD outcomes (no trade opened).
Same column structure as Trade Attribution.

**Sheet 4 — "Agent Summary"**
One row per agent for the day.
Columns: Agent | Calls | Prompt Tokens | Completion Tokens | Total Tokens | Cost (USD)

**Sheet 5 — "Daily Totals"**
One row per provider, plus a grand total row.
Columns: Provider | Calls | Total Tokens | Cost (USD)
Plus a summary box: total calls, total tokens, total cost.

**Formatting:** Frozen header rows, alternating row shading, bold subtotals and totals, cost columns in `$0.000000` format (6 decimal places — costs are small), auto column widths, professional blue header style matching existing ledger.

### 6. Email Attachment — `src/notifier/email_sender.py`

New function alongside existing `send_html_email`:

```python
def send_email_with_attachment(
    subject: str,
    html_body: str,
    text_body: str,
    attachment_path: str,
    attachment_name: str,
) -> None:
```

Uses `MIMEMultipart("mixed")` with the `.xlsx` encoded as `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`. Recipients from `EMAIL_RECIPIENT` env var (same as all other emails).

### 7. Scheduler Job — `src/notifier/jobs.py`

New async function `token_usage_report_job()`:

1. Query `TokenUsageLog` for `created_at >= today 00:00 IST`
2. If zero rows → log skip, return
3. Call `write_token_usage_report(rows, output_path)` → temp `.xlsx`
4. Check `EmailLog` for `email_type="token_usage_report"` + today's date (dedup)
5. Call `send_email_with_attachment(...)`
6. Write `EmailLog` row with `email_type="token_usage_report"`, `digest_date=today`
7. Write `SchedulerJobRun` row (same as all other jobs)

### 8. Scheduler Registration — `src/scheduler/scheduler.py`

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

---

## Files Changed

| File | Type | Change |
|---|---|---|
| `src/data/database.py` | Modified | Add `TokenUsageLog` SQLAlchemy model |
| `src/ai/llm_call_context.py` | New | `LLMCallContext` dataclass + ContextVar helpers |
| `src/ai/token_pricing.py` | New | Provider pricing config dict |
| `src/brain/rate_limiter.py` | Modified | Extract usage + write `TokenUsageLog` row after invoke |
| `src/agents/decision_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/fundamental_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/technical_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/trend_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/news_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/research_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/decision_agent_mcx.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/macro_agent.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/technical_agent_mcx.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/trend_agent_mcx.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/news_agent_mcx.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/agents/commodity/research_agent_mcx.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/brain/ripple_expander.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/brain/reverse_trigger.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/brain/position_analyser.py` | Modified | Add `set_llm_context(...)` before LLM call |
| `src/notifier/token_usage_report_writer.py` | New | openpyxl 5-sheet Excel report writer |
| `src/notifier/email_sender.py` | Modified | Add `send_email_with_attachment()` |
| `src/notifier/jobs.py` | Modified | Add `token_usage_report_job()` |
| `src/scheduler/scheduler.py` | Modified | Register job at 21:00 IST Mon–Fri |

---

## Out of Scope

- Historical cross-day reports (today only per report)
- Cost alerting / budget caps (separate feature)
- Token usage for non-LLM API calls (broker, data feeds)
- Retry call deduplication (if a call is retried 3x, each attempt is logged separately — accurate representation of actual spend)
