"""
News Analysis Agent — fetches and analyzes financial news for sentiment.
Replaces keyword-based mock with LLM-powered sentiment analysis.
"""
from src.services.news_service import get_company_news
from src.ai.llm_provider import get_llm_for_summarization
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


NEWS_SYSTEM_PROMPT = """You are a financial news analyst. Given a list of recent news headlines
and summaries about a stock, determine:

1. Overall Sentiment: Bullish / Bearish / Neutral
2. A sentiment score from 0 to 10 (0 = very negative, 5 = neutral, 10 = very positive)
3. Key catalysts driving the sentiment
4. A brief summary of the news landscape

Return your response in this exact format:
SENTIMENT: [Bullish/Bearish/Neutral]
SCORE: [number 0-10]
CATALYSTS: [comma-separated list]
SUMMARY: [2-3 sentences]"""


def run_news_analysis(ticker: str, days_back: int = 30) -> dict:
    """
    Execute news analysis for a stock.

    Returns:
        dict with: sentiment, score, positive_count, negative_count,
                   neutral_count, key_headlines, catalysts, summary
    """
    # Step 1: Fetch news
    articles = get_company_news(ticker, days_back=days_back)

    if not articles:
        return {
            "sentiment": "Neutral",
            "score": 5.0,
            "positive_count": 0,
            "negative_count": 0,
            "neutral_count": 0,
            "key_headlines": [],
            "catalysts": [],
            "summary": "No recent news available for analysis.",
        }

    # Step 2: Rule-based quick classification
    pos, neg, neu = _classify_articles(articles)

    # Step 3: LLM-powered deep analysis
    llm_result = _llm_analyze_news(ticker, articles)

    # Step 4: Combine results
    key_headlines = [a["title"] for a in articles[:5]]

    return {
        "sentiment": llm_result.get("sentiment", _rule_sentiment(pos, neg, neu)),
        "score": llm_result.get("score", _rule_score(pos, neg, len(articles))),
        "positive_count": pos,
        "negative_count": neg,
        "neutral_count": neu,
        "key_headlines": key_headlines,
        "catalysts": llm_result.get("catalysts", []),
        "summary": llm_result.get("summary", ""),
    }


def _classify_articles(articles: list) -> tuple:
    """Quick keyword-based classification as a baseline."""
    pos_words = {"growth", "up", "surge", "profits", "positive", "buy", "gain",
                 "high", "beats", "strong", "upgrade", "bullish", "record"}
    neg_words = {"drop", "down", "fall", "loss", "negative", "sell", "lawsuit",
                 "penalty", "miss", "weak", "downgrade", "bearish", "decline"}

    pos = neg = neu = 0
    for article in articles:
        text = (article.get("title", "") + " " + article.get("summary", "")).lower()
        p = sum(1 for w in pos_words if w in text)
        n = sum(1 for w in neg_words if w in text)

        if p > n:
            pos += 1
        elif n > p:
            neg += 1
        else:
            neu += 1

    return pos, neg, neu


def _rule_sentiment(pos: int, neg: int, neu: int) -> str:
    total = pos + neg + neu
    if total == 0:
        return "Neutral"
    if pos / total > 0.5:
        return "Bullish"
    if neg / total > 0.5:
        return "Bearish"
    return "Neutral"


def _rule_score(pos: int, neg: int, total: int) -> float:
    if total == 0:
        return 5.0
    score = 5.0 + (pos / total * 5) - (neg / total * 5)
    return round(max(0.0, min(10.0, score)), 1)


def _llm_analyze_news(ticker: str, articles: list) -> dict:
    """Use LLM for deep sentiment analysis of news articles."""
    try:
        llm = get_llm_for_summarization()

        # Format articles for the prompt
        articles_text = ""
        for i, a in enumerate(articles[:10], 1):
            articles_text += f"\n{i}. {a.get('title', 'No title')}"
            if a.get("summary"):
                articles_text += f"\n   {a['summary'][:200]}"

        prompt = f"""Analyze these recent news articles about {ticker}:
{articles_text}

Determine the overall sentiment, score, key catalysts, and provide a summary."""

        messages = [
            SystemMessage(content=NEWS_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="news_agent",
            call_purpose="news sentiment",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return _parse_llm_response(response.content)

    except Exception:
        return {}


def _parse_llm_response(text: str) -> dict:
    """Parse the structured LLM response."""
    result = {}
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.startswith("SENTIMENT:"):
            result["sentiment"] = line.split(":", 1)[1].strip()
        elif line.startswith("SCORE:"):
            try:
                result["score"] = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("CATALYSTS:"):
            cats = line.split(":", 1)[1].strip()
            result["catalysts"] = [c.strip() for c in cats.split(",") if c.strip()]
        elif line.startswith("SUMMARY:"):
            result["summary"] = line.split(":", 1)[1].strip()
    return result
