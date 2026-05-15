"""
Technical Analysis Agent — evaluates price behavior and trading indicators.
Uses pandas-ta indicators + LLM reasoning.
"""
from src.services.market_data_service import get_historical_prices
from src.analysis.technical_indicators import compute_technical_indicators
from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


TECHNICAL_SYSTEM_PROMPT = """You are a technical analyst specializing in stock price analysis.
Given technical indicators, evaluate the price behavior and determine:
1. Trend direction (Bullish / Bearish / Sideways)
2. A technical score from 0 to 10
3. Support and resistance levels
4. Key observations

Return your response in this exact format:
TREND: [Bullish/Bearish/Sideways]
SCORE: [number 0-10]
OBSERVATIONS: [brief analysis]"""


def run_technical_analysis(ticker: str, period: str = "5y") -> dict:
    """
    Execute technical analysis for a stock.

    Returns:
        dict with: trend, score, rsi, macd_signal, sma_50, sma_200,
                   bollinger_upper, bollinger_lower, atr, volume_trend,
                   support, resistance, summary
    """
    # Step 1: Fetch historical prices
    price_df = get_historical_prices(ticker, period=period)
    if price_df.empty:
        return {"error": "No price data available", "score": 0, "trend": "Unknown"}

    # Step 2: Compute indicators
    indicators = compute_technical_indicators(price_df)
    if "error" in indicators:
        return indicators

    # Step 3: Rule-based scoring
    score, trend = _compute_technical_score(indicators)

    # Step 4: LLM summary
    summary = _generate_llm_summary(ticker, indicators, score, trend)

    return {
        "trend": trend,
        "score": score,
        "rsi": indicators.get("rsi"),
        "macd_signal": indicators.get("macd_crossover", "Neutral"),
        "sma_50": indicators.get("sma_50"),
        "sma_200": indicators.get("sma_200"),
        "bollinger_upper": indicators.get("bollinger_upper"),
        "bollinger_lower": indicators.get("bollinger_lower"),
        "atr": indicators.get("atr"),
        "volume_trend": indicators.get("volume_trend"),
        "support": indicators.get("support"),
        "resistance": indicators.get("resistance"),
        "current_price": indicators.get("current_price"),
        "summary": summary,
    }


def _compute_technical_score(indicators: dict) -> tuple:
    """Rule-based technical scoring. Returns (score, trend)."""
    score = 5.0
    trend = "Sideways"

    sma_50 = indicators.get("sma_50")
    sma_200 = indicators.get("sma_200")
    rsi = indicators.get("rsi")

    # Moving average crossover
    if sma_50 is not None and sma_200 is not None:
        if sma_50 > sma_200:
            trend = "Bullish"
            score += 2
        elif sma_50 < sma_200:
            trend = "Bearish"
            score -= 2

    # RSI
    if rsi is not None:
        if rsi > 70:
            score -= 1  # Overbought
        elif rsi < 30:
            score += 1  # Oversold rebound opportunity
        elif 55 <= rsi <= 70:
            score += 1  # Strong momentum

    # MACD crossover
    macd_cross = indicators.get("macd_crossover")
    if macd_cross == "Bullish crossover":
        score += 1
    elif macd_cross == "Bearish crossover":
        score -= 1

    # Volume trend
    vol_trend = indicators.get("volume_trend")
    if vol_trend == "Increasing" and trend == "Bullish":
        score += 0.5
    elif vol_trend == "Increasing" and trend == "Bearish":
        score -= 0.5

    score = round(max(0.0, min(10.0, score)), 1)
    return score, trend


def _generate_llm_summary(ticker: str, indicators: dict, score: float, trend: str) -> str:
    """Use LLM to generate a human-readable technical summary."""
    try:
        llm = get_llm()
        indicators_text = "\n".join(
            f"  {k}: {v}" for k, v in indicators.items() if v is not None
        )
        prompt = f"""Analyze the technical indicators for {ticker}:
{indicators_text}

Rule-based score: {score}/10
Trend: {trend}

Provide a 2-3 sentence technical analysis summary."""

        messages = [
            SystemMessage(content=TECHNICAL_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="technical_agent",
            call_purpose="technical summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
