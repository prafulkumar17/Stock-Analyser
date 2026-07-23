"""
Ripple expander — one LLM call per article → 3-tier RippleGraph.

Branching caps and conviction pruning are enforced in CODE after the LLM
responds. This is intentional: prompt-based limits drift, code-based limits
do not.
"""
import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from src.brain.schemas import Article, RippleGraph, RippleNode
from src.brain.utils import strip_markdown_fences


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
  asset_hint: NSE/BSE ticker (e.g. "IGL.NS", "RELIANCE.NS"), MCX symbol (e.g. "MCX_CRUDEOIL", "MCX_GOLD"),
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
    llm = _llm_provider.get_llm_for_reasoning()

    user_prompt = f"""ARTICLE:
TITLE: {article.title}
SUMMARY: {article.summary or "(no summary)"}
SOURCE: {article.source}
PUBLISHED: {article.published_at}

Produce the ripple graph."""

    set_llm_context(LLMCallContext(
        agent_name="ripple_expander",
        call_purpose="3-tier ripple graph expansion",
        ticker="",
        asset_class="",
        signal_timestamp=get_pipeline_timestamp(),
    ))
    response = llm.invoke([
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ])

    graph = _parse_response(response.content)
    graph = _apply_caps_and_pruning(graph)
    return graph


def _parse_response(text: str) -> RippleGraph:
    cleaned = strip_markdown_fences(text)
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

    # Build node lists directly — bypass RippleGraph validator here because
    # the LLM may return more nodes than the caps allow. Caps are enforced
    # in _apply_caps_and_pruning immediately after this call.
    tier_1 = [RippleNode(**n) for n in data["tier_1"]]
    tier_2 = [RippleNode(**n) for n in data["tier_2"]]
    tier_3 = [RippleNode(**n) for n in data["tier_3"]]

    return RippleGraph.model_construct(
        event=data.get("event", ""),
        tier_1=tier_1,
        tier_2=tier_2,
        tier_3=tier_3,
    )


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
