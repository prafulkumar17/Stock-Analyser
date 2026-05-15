"""
Commodity Research Agent — runs only when decision is BUY/SELL.
Reuses the existing src.agents.research_agent.run_commodity_research
helper for Moneycontrol news, then layers an LLM brief.
"""
import logging
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as llm_provider
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp
from src.agents.research_agent import run_commodity_research


logger = logging.getLogger(__name__)


_SYSTEM = """You are a senior commodities research analyst. Given a BUY or
SELL recommendation on an MCX commodity, produce:
1. KEY DEVELOPMENTS: 3-5 bullet points (macro + technical context)
2. RISKS: 2-3 risks specific to this commodity
3. RESEARCH SUMMARY: 3-4 sentences

Format:
KEY_DEVELOPMENTS:
- bullet
RISKS:
- risk
RESEARCH_SUMMARY: text"""


def run_mcx_research(
    *,
    symbol: str,
    decision: str,
    macro: dict,
    technical: dict,
    news: dict,
) -> Optional[dict]:
    if decision not in ("BUY", "SELL"):
        return None

    display_name = symbol.replace("_", " ").title()
    try:
        mc_brief = run_commodity_research(display_name)
    except Exception as e:
        logger.warning("[MCX:%s] mc research failed: %s", symbol, e)
        mc_brief = {"moneycontrol_news": [], "key_developments": [], "risks": [],
                    "research_summary": ""}

    llm_brief = _llm_brief(symbol, decision, macro, technical, news, mc_brief)

    return {
        "moneycontrol_news": mc_brief.get("moneycontrol_news", [])[:10],
        "mc_price_data": None,
        "key_developments": llm_brief.get("key_developments")
                            or mc_brief.get("key_developments", []),
        "risks": llm_brief.get("risks") or mc_brief.get("risks", []),
        "research_summary": (llm_brief.get("research_summary")
                             or mc_brief.get("research_summary", "")
                             or "Research brief unavailable."),
    }


def _llm_brief(symbol, decision, macro, technical, news, mc) -> dict:
    try:
        llm = llm_provider.get_llm()
        head = "\n".join(f"- {a.get('title','')}" for a in mc.get("moneycontrol_news", [])[:8])
        prompt = f"""Recommendation: {decision} on MCX {symbol}.

Macro setup: {macro.get('macro_narrative','')}
Technical: trend={technical.get('trend')}, RSI={technical.get('rsi')}, price={technical.get('current_price')}
News sentiment: {news.get('sentiment')}

Recent Moneycontrol headlines:
{head or '(none)'}

Produce the brief."""
        msgs = [SystemMessage(content=_SYSTEM), HumanMessage(content=prompt)]
        set_llm_context(LLMCallContext(
            agent_name="research_agent_mcx",
            call_purpose="MCX research synthesis",
            ticker=symbol,
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return _parse(llm.invoke(msgs).content)
    except Exception as e:
        logger.warning("[MCX:%s] research LLM unavailable: %s", symbol, e)
        return {}


def _parse(text: str) -> dict:
    out = {"key_developments": [], "risks": [], "research_summary": ""}
    section = None
    for line in text.strip().splitlines():
        line = line.strip()
        if line.startswith("KEY_DEVELOPMENTS:"):
            section = "key_developments"; continue
        if line.startswith("RISKS:"):
            section = "risks"; continue
        if line.startswith("RESEARCH_SUMMARY:"):
            out["research_summary"] = line.split(":", 1)[1].strip()
            section = "summary"; continue
        if section in ("key_developments", "risks") and line.startswith("- "):
            out[section].append(line[2:].strip())
        elif section == "summary" and line:
            out["research_summary"] += " " + line
    return out
