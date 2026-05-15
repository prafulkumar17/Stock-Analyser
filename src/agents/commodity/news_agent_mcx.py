"""
Commodity News Agent — same shape as src/agents/news_agent.py
but queries the news service with keywords from the symbol config rather
than the raw ticker string.
"""
import logging

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp
from src.services.news_service import get_company_news


logger = logging.getLogger(__name__)


NEWS_SYSTEM_PROMPT = """You are a commodities news analyst. Given headlines
about a commodity, determine:
1. Overall Sentiment: Bullish / Bearish / Neutral
2. A sentiment score 0-10
3. Key catalysts driving sentiment
4. A 2-3 sentence summary

Return:
SENTIMENT: [Bullish/Bearish/Neutral]
SCORE: [0-10]
CATALYSTS: [comma-separated list]
SUMMARY: [2-3 sentences]"""


def run_mcx_news_analysis(symbol: str, symbol_cfg: dict, days_back: int = 30) -> dict:
    keywords = symbol_cfg.get("news_keywords") or [symbol.lower()]
    query = " OR ".join(keywords[:3])
    try:
        articles = get_company_news(query, days_back=days_back) or []
    except Exception as e:
        logger.warning("[MCX:%s] news fetch failed: %s", symbol, e)
        articles = []

    if not articles:
        return {
            "sentiment": "Neutral",
            "score": 5.0,
            "positive_count": 0,
            "negative_count": 0,
            "neutral_count": 0,
            "key_headlines": [],
            "catalysts": [],
            "summary": "No recent news available.",
        }

    pos, neg, neu = _classify(articles)
    llm = _llm_analyze(symbol, articles)
    return {
        "sentiment": llm.get("sentiment", _rule_sentiment(pos, neg, neu)),
        "score": llm.get("score", _rule_score(pos, neg, len(articles))),
        "positive_count": pos,
        "negative_count": neg,
        "neutral_count": neu,
        "key_headlines": [a.get("title", "") for a in articles[:5]],
        "catalysts": llm.get("catalysts", []),
        "summary": llm.get("summary", ""),
    }


_POS = {"surge", "rally", "up", "gain", "high", "strong", "buy", "bullish",
        "record", "supply cut", "shortage", "deficit"}
_NEG = {"drop", "fall", "down", "loss", "weak", "sell", "bearish",
        "decline", "supply glut", "surplus", "oversupply"}


def _classify(articles: list) -> tuple[int, int, int]:
    pos = neg = neu = 0
    for a in articles:
        text = ((a.get("title") or "") + " " + (a.get("summary") or "")).lower()
        p = sum(1 for w in _POS if w in text)
        n = sum(1 for w in _NEG if w in text)
        if p > n: pos += 1
        elif n > p: neg += 1
        else: neu += 1
    return pos, neg, neu


def _rule_sentiment(pos: int, neg: int, neu: int) -> str:
    total = pos + neg + neu
    if total == 0: return "Neutral"
    if pos / total > 0.5: return "Bullish"
    if neg / total > 0.5: return "Bearish"
    return "Neutral"


def _rule_score(pos: int, neg: int, total: int) -> float:
    if total == 0: return 5.0
    return round(max(0.0, min(10.0, 5.0 + (pos / total * 5) - (neg / total * 5))), 1)


def _llm_analyze(symbol: str, articles: list) -> dict:
    try:
        llm = _llm_provider.get_llm_for_summarization()
        body = "\n".join(
            f"{i}. {a.get('title','')}\n   {(a.get('summary') or '')[:200]}"
            for i, a in enumerate(articles[:10], 1)
        )
        msgs = [
            SystemMessage(content=NEWS_SYSTEM_PROMPT),
            HumanMessage(content=f"Recent news for {symbol}:\n{body}\n\nAnalyze."),
        ]
        set_llm_context(LLMCallContext(
            agent_name="news_agent_mcx",
            call_purpose="MCX news sentiment",
            ticker="",
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return _parse(llm.invoke(msgs).content)
    except Exception as e:
        logger.warning("[MCX:%s] news LLM unavailable: %s", symbol, e)
        return {}


def _parse(text: str) -> dict:
    out: dict = {}
    for line in text.strip().splitlines():
        line = line.strip()
        if line.startswith("SENTIMENT:"):
            out["sentiment"] = line.split(":", 1)[1].strip()
        elif line.startswith("SCORE:"):
            try:
                out["score"] = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("CATALYSTS:"):
            cats = line.split(":", 1)[1].strip()
            out["catalysts"] = [c.strip() for c in cats.split(",") if c.strip()]
        elif line.startswith("SUMMARY:"):
            out["summary"] = line.split(":", 1)[1].strip()
    return out
