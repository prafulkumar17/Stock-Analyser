"""
Position thesis analyser — one Gemini call per open equity/option position.

Compares the original BrainCall entry thesis against a fresh PerAssetSnapshot
and returns a structured verdict: HOLD/EXIT/REVERSE, updated conviction score,
one-paragraph reasoning, and what-changed bullets.

Inputs are plain dicts (not ORM objects) so this module has no SQLAlchemy
dependency and can be called from thread-pool workers safely.
"""
import json
from datetime import datetime

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, set_llm_context
from src.brain.schemas import PerAssetSnapshot
from src.brain.utils import strip_markdown_fences


_SYSTEM_PROMPT = """You are a senior cross-asset analyst for the Indian markets.

You are reviewing an open paper trade. You will receive:
- The original entry thesis: direction, conviction, reasoning, ripple context
- Current position state: price, unrealised P&L, days open
- Fresh analysis: technical score, fundamental score, decision agent output

Decide whether the original thesis still holds.

Respond with VALID JSON ONLY. No prose, no markdown fences. Schema:
{
  "action": "HOLD" | "EXIT" | "REVERSE",
  "updated_conviction": <float 0.0-1.0>,
  "reasoning": "<one paragraph, 2-4 sentences>",
  "changes": ["<bullet 1>", "<bullet 2>", ...]
}

Rules:
- action must be exactly "HOLD", "EXIT", or "REVERSE"
- updated_conviction must be 0.0-1.0
- changes must be 2-5 bullets covering technical, news, and fundamental deltas
- Use EXIT when the thesis has materially weakened or stop-loss logic applies
- Use REVERSE only when a strong counter-thesis has emerged"""


def compare_thesis(
    bc_data: dict,
    trade: dict,
    snapshot: PerAssetSnapshot,
) -> dict:
    """
    Single Gemini call comparing entry thesis to current conditions.

    Args:
        bc_data:  BrainCall fields — conviction, reasoning, ripple_chain_json
        trade:    PaperTrade fields — ticker, direction, entry_price, etc.
        snapshot: Fresh PerAssetSnapshot from run_analysis()

    Returns:
        dict with keys: action, updated_conviction, reasoning, changes

    Raises:
        ValueError: if the LLM response cannot be parsed or fails validation
    """
    user_msg = _build_prompt(bc_data, trade, snapshot)
    llm = _llm_provider.get_llm()
    ticker = trade.get("ticker", "") if trade else ""
    set_llm_context(LLMCallContext(
        agent_name="position_analyser",
        call_purpose="position thesis validation",
        ticker=ticker,
        asset_class="MCX" if ticker.upper().startswith("MCX_") else "NSE",
        signal_timestamp=None,
    ))
    response = llm.invoke([
        SystemMessage(content=_SYSTEM_PROMPT),
        HumanMessage(content=user_msg),
    ])
    raw = response.content if hasattr(response, "content") else str(response)
    return _parse_response(raw)


def _build_prompt(bc_data: dict, trade: dict, snapshot: PerAssetSnapshot) -> str:
    now = datetime.utcnow()
    opened_at = trade.get("opened_at")
    days_open = (now - opened_at).days if opened_at else 0
    horizon = trade.get("time_horizon_days") or 0
    days_remaining = max(0, horizon - days_open)
    notional = trade.get("notional_inr") or 0.0
    unrealized = trade.get("unrealized_pnl_inr") or 0.0
    unrealized_pct = unrealized / notional if notional else 0.0

    return (
        f"OPEN POSITION: {trade.get('ticker')} ({trade.get('direction')})\n\n"
        f"--- ENTRY THESIS ---\n"
        f"Entry price:       {trade.get('entry_price')}\n"
        f"Conviction:        {bc_data.get('conviction', 0.0):.2f}\n"
        f"Tier / Conflict:   {trade.get('tier')} / {trade.get('conflict_bucket')}\n"
        f"Reasoning:         {bc_data.get('reasoning') or 'N/A'}\n"
        f"Ripple context:    {_truncate_ripple(bc_data.get('ripple_chain_json'))}\n\n"
        f"--- CURRENT POSITION STATE ---\n"
        f"Current price:     {trade.get('current_price') or 'unknown'}\n"
        f"Unrealised P&L:    {unrealized:.2f} INR ({unrealized_pct:.2%})\n"
        f"Days open:         {days_open} of {horizon or 'N/A'} ({days_remaining} remaining)\n"
        f"Stop-loss:         {trade.get('stop_loss') or 'N/A'}\n"
        f"Target:            {trade.get('target_price') or 'N/A'}\n\n"
        f"--- FRESH ANALYSIS (as of now) ---\n"
        f"Technical score:   {snapshot.technical_score:.1f}/10  Trend: {snapshot.trend}\n"
        f"RSI:               {snapshot.rsi or 'N/A'}  MACD: {snapshot.macd_signal or 'N/A'}\n"
        f"Fundamental score: {snapshot.fundamental_score:.1f}/10\n"
        f"Decision verdict:  {snapshot.decision or 'N/A'} (score: {snapshot.final_score or 'N/A'})\n\n"
        f"Should we HOLD, EXIT, or REVERSE?"
    )


def _truncate_ripple(ripple_json: str | None, max_chars: int = 500) -> str:
    if not ripple_json:
        return "N/A"
    try:
        text = json.dumps(json.loads(ripple_json), default=str)
    except (json.JSONDecodeError, TypeError):
        text = str(ripple_json)
    return text[:max_chars] + ("…" if len(text) > max_chars else "")


def _parse_response(raw: str) -> dict:
    """Strip markdown fences, parse JSON, validate required fields."""
    cleaned = strip_markdown_fences(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM returned non-JSON: {raw[:300]!r}") from exc

    action = str(data.get("action", "")).upper().strip()
    if action not in ("HOLD", "EXIT", "REVERSE"):
        raise ValueError(f"Invalid action from LLM: {action!r}")

    raw_conviction = data.get("updated_conviction")
    try:
        conviction = float(raw_conviction)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid updated_conviction: {raw_conviction!r}") from exc
    if not 0.0 <= conviction <= 1.0:
        raise ValueError(f"updated_conviction {conviction} out of range [0.0, 1.0]")

    return {
        "action": action,
        "updated_conviction": conviction,
        "reasoning": str(data.get("reasoning", "")),
        "changes": [str(c) for c in (data.get("changes") or [])],
    }
