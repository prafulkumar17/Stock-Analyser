"""
Token usage logger — called from RateLimitedLLM.invoke() after every LLM response.

Reads call context from ContextVar (set by each agent before invoking).
Writes one TokenUsageLog row per call. Never raises — must not affect trade signals.

Uses lazy imports inside log_if_usage() to avoid circular import issues at module load.
"""
import logging
from src.data.database import SessionLocal, TokenUsageLog  # noqa: E402 — no circular risk

logger = logging.getLogger(__name__)


def _extract_usage(response) -> dict | None:
    """
    Extract token counts from a LangChain AIMessage response.

    Tries usage_metadata first (LangChain 0.2+ standard, both providers).
    Falls back to response_metadata['token_usage'] for older OpenAI/OpenRouter style.
    Returns None if no usage data is available (provider did not include it).
    """
    meta = getattr(response, "usage_metadata", None)
    if meta and isinstance(meta, dict) and "input_tokens" in meta:
        inp = int(meta.get("input_tokens") or 0)
        out = int(meta.get("output_tokens") or 0)
        total = int(meta.get("total_tokens") or 0) or (inp + out)
        if inp > 0 or out > 0:
            return {"input_tokens": inp, "output_tokens": out, "total_tokens": total}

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
