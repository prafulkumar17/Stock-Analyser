"""
Reverse trigger — detects new high-conviction news contradicting an open thesis.

Only fires for tier-1 nodes with conviction >= MIN_REVERSE_CONVICTION that
match an asset with an opposite-direction open thesis. One LLM call per match.
"""
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.orm import Session

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from src.brain.memory import find_open_thesis_opposite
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

    llm = _llm_provider.get_llm_for_reasoning()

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

    set_llm_context(LLMCallContext(
        agent_name="reverse_trigger",
        call_purpose="thesis contradiction detection",
        ticker=node.asset_hint,
        asset_class="MCX" if node.asset_hint.upper().startswith("MCX_") else "NSE",
        signal_timestamp=get_pipeline_timestamp(),
    ))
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
