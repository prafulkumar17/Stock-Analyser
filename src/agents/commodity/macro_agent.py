"""
Macro-driver Agent — commodity equivalent of fundamental_agent for equities.

v1 implementation: keyword-counting on news headlines + LLM narrative.
"""
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp
from src.services.news_service import get_company_news


logger = logging.getLogger(__name__)


MACRO_SYSTEM_PROMPT = """You are a commodities macro analyst. Given recent
news headlines about a commodity and its primary macro drivers, summarize
the macro setup (bullish/bearish/balanced) in 2-3 sentences. Be specific
about which drivers are pulling which way."""


_BULLISH_WORDS = {
    "bullish", "rally", "surge", "rise", "up", "supply cut", "shortage",
    "deficit", "demand", "strong", "high", "record", "buy", "dovish",
    "stimulus", "rate cut", "weak dollar", "outflows reversed",
}
_BEARISH_WORDS = {
    "bearish", "fall", "drop", "decline", "down", "supply glut", "surplus",
    "oversupply", "weak demand", "low", "miss", "sell", "hawkish",
    "rate hike", "strong dollar", "outflows", "hike",
}


def run_macro_analysis(symbol: str, symbol_cfg: dict) -> dict:
    """
    Score the macro backdrop for a commodity from recent news.

    Returns:
        dict: {'score': float (0-10), 'macro_narrative': str,
               'positive_count': int, 'negative_count': int,
               'drivers': list[str]}
    """
    keywords: list[str] = symbol_cfg.get("news_keywords") or [symbol.lower()]
    drivers: list[str] = symbol_cfg.get("primary_macro_drivers") or []

    query = " OR ".join(keywords[:3])
    try:
        articles = get_company_news(query, days_back=30) or []
    except Exception as e:
        logger.warning("[MCX:%s] macro news fetch failed: %s", symbol, e)
        articles = []

    pos, neg = _score_articles(articles)

    total = max(pos + neg, 1)
    score = 5.0 + ((pos - neg) / total) * 4.0
    score = round(max(0.0, min(10.0, score)), 1)

    narrative = _llm_narrative(symbol, drivers, articles, score)

    return {
        "score": score,
        "macro_narrative": narrative,
        "positive_count": pos,
        "negative_count": neg,
        "drivers": drivers,
    }


def _score_articles(articles: list) -> tuple[int, int]:
    pos = neg = 0
    for a in articles:
        text = ((a.get("title") or "") + " " + (a.get("summary") or "")).lower()
        p = sum(1 for w in _BULLISH_WORDS if w in text)
        n = sum(1 for w in _BEARISH_WORDS if w in text)
        if p > n:
            pos += 1
        elif n > p:
            neg += 1
    return pos, neg


def _llm_narrative(
    symbol: str, drivers: list[str], articles: list, score: float,
) -> str:
    try:
        llm = get_llm()
        headlines = "\n".join(
            f"- {a.get('title', '')}" for a in articles[:8]
        ) or "(no recent news)"
        prompt = f"""Macro setup for {symbol}.
Primary drivers: {', '.join(drivers) or '(none configured)'}
Recent headlines:
{headlines}

Rule-based macro score: {score}/10
Provide a 2-3 sentence summary of the macro backdrop."""
        msgs = [
            SystemMessage(content=MACRO_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="macro_agent",
            call_purpose="commodity macro sentiment",
            ticker="",
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return llm.invoke(msgs).content.strip()
    except Exception as e:
        logger.warning("[MCX:%s] macro LLM narrative unavailable: %s", symbol, e)
        return f"Macro narrative unavailable: {e}"
