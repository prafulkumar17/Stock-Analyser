"""
Call-level context for LLM token tracking.

Two ContextVars:
  _call_ctx     — per-call metadata (agent, purpose, ticker); set by each agent
  _pipeline_ts  — pipeline timestamp shared across all agents in one analysis run;
                  set once at the top of run_analysis() / run_commodity_analysis() /
                  run_brain_for_article()
"""
from contextvars import ContextVar
from dataclasses import dataclass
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
