"""
Commodity Technical Agent — mirror of src/agents/technical_agent.py
but uses the continuous-contract MCX history service.
"""
import logging

import pandas as pd
from langchain_core.messages import HumanMessage, SystemMessage

from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp
from src.analysis.technical_indicators import compute_technical_indicators
from src.services.mcx_data_service import get_continuous_mcx_history


logger = logging.getLogger(__name__)


TECHNICAL_SYSTEM_PROMPT = """You are a commodities technical analyst.
Given indicator readings on an MCX commodity future, summarize trend
direction, momentum, and notable levels in 2-3 sentences."""


def run_mcx_technical_analysis(symbol: str, symbol_cfg: dict, days: int = 90) -> dict:
    """
    Compute technical indicators on a back-adjusted continuous-contract series.

    Returns: dict with score, trend, rsi, macd_signal, sma_50, sma_200,
             current_price, atr, support, resistance, history_df, summary.
             history_df is the raw DataFrame for downstream agents (trend).
    """
    df = get_continuous_mcx_history(symbol, symbol_cfg, days=days)
    neutral = {
        "score": 5.0,
        "trend": "Unknown",
        "rsi": None,
        "macd_signal": None,
        "sma_50": None,
        "sma_200": None,
        "current_price": None,
        "atr": None,
        "support": None,
        "resistance": None,
        "history_df": df,
        "summary": "Insufficient price history for technical analysis.",
    }
    if df.empty or len(df) < 30:
        logger.warning(
            "[MCX:%s] technical: %d bars, returning neutral", symbol, len(df))
        return neutral

    indicators = compute_technical_indicators(df.reset_index(drop=True))
    if "error" in indicators:
        logger.warning("[MCX:%s] technical: %s", symbol, indicators["error"])
        return neutral

    score, trend = _score_technicals(indicators)
    summary = _llm_summary(symbol, indicators, score, trend)

    return {
        "score": score,
        "trend": trend,
        "rsi": indicators.get("rsi"),
        "macd_signal": indicators.get("macd_crossover", "Neutral"),
        "sma_50": indicators.get("sma_50"),
        "sma_200": indicators.get("sma_200"),
        "current_price": indicators.get("current_price"),
        "atr": indicators.get("atr"),
        "support": indicators.get("support"),
        "resistance": indicators.get("resistance"),
        "history_df": df,
        "summary": summary,
    }


def _score_technicals(indicators: dict) -> tuple[float, str]:
    score = 5.0
    trend = "Sideways"

    sma_50 = indicators.get("sma_50")
    sma_200 = indicators.get("sma_200")
    rsi = indicators.get("rsi")

    if sma_50 is not None and sma_200 is not None:
        if sma_50 > sma_200:
            trend = "Bullish"; score += 3
        elif sma_50 < sma_200:
            trend = "Bearish"; score -= 3

    if rsi is not None:
        if rsi > 70:
            score -= 1
        elif rsi < 30:
            score += 1
        elif 55 <= rsi <= 70:
            score += 1

    macd_cross = indicators.get("macd_crossover")
    if macd_cross == "Bullish crossover":
        score += 1
    elif macd_cross == "Bearish crossover":
        score -= 1

    score = round(max(0.0, min(10.0, score)), 1)
    return score, trend


def _llm_summary(symbol: str, indicators: dict, score: float, trend: str) -> str:
    try:
        llm = get_llm()
        ind_text = "\n".join(
            f"  {k}: {v}" for k, v in indicators.items() if v is not None
        )
        prompt = f"""Technicals for {symbol} (continuous-contract):
{ind_text}

Rule-based score: {score}/10
Trend: {trend}

Provide a 2-3 sentence summary."""
        msgs = [
            SystemMessage(content=TECHNICAL_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="technical_agent_mcx",
            call_purpose="MCX technical analysis",
            ticker=symbol,
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return llm.invoke(msgs).content.strip()
    except Exception as e:
        logger.warning("[MCX:%s] technical LLM unavailable: %s", symbol, e)
        return f"Technical analysis available; LLM summary failed: {e}"
