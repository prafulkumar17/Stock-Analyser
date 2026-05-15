"""
Commodity Trend Agent — slim wrapper around src.analysis.trend_analysis
that runs on a DataFrame already fetched by the technical node, avoiding
a duplicate Upstox call.
"""
import logging

import pandas as pd
from langchain_core.messages import HumanMessage, SystemMessage

from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp
from src.analysis.trend_analysis import compute_trend_analysis


logger = logging.getLogger(__name__)


_PROMPT = """You are a commodities market strategist analyzing long-term trends.
Given CAGR, volatility, drawdowns, and trend direction, give a concise
summary of the long-term behaviour and what it means for a position trader."""


def run_mcx_trend_analysis(symbol: str, history_df: pd.DataFrame) -> dict:
    if history_df.empty:
        return {
            "cagr_5y": None,
            "historical_volatility": None,
            "max_drawdown": None,
            "trend_direction": "Unknown",
            "trend_strength": None,
            "summary": "No price history available.",
        }
    metrics = compute_trend_analysis(history_df.reset_index(drop=True))
    if "error" in metrics:
        logger.warning("[MCX:%s] trend: %s", symbol, metrics["error"])
        return {
            "cagr_5y": None, "historical_volatility": None,
            "max_drawdown": None, "trend_direction": "Unknown",
            "trend_strength": None, "summary": metrics["error"],
        }
    summary = _llm_summary(symbol, metrics)
    return {
        "cagr_5y": metrics.get("cagr_5y"),
        "historical_volatility": metrics.get("historical_volatility"),
        "max_drawdown": metrics.get("max_drawdown"),
        "trend_direction": metrics.get("trend_direction", "Unknown"),
        "trend_strength": metrics.get("trend_strength"),
        "summary": summary,
    }


def _llm_summary(symbol: str, metrics: dict) -> str:
    try:
        llm = get_llm()
        text = "\n".join(f"  {k}: {v}" for k, v in metrics.items() if v is not None)
        msgs = [
            SystemMessage(content=_PROMPT),
            HumanMessage(content=f"Trend metrics for {symbol}:\n{text}\n\nProvide a 2-3 sentence summary."),
        ]
        set_llm_context(LLMCallContext(
            agent_name="trend_agent_mcx",
            call_purpose="MCX trend analysis",
            ticker=symbol,
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return llm.invoke(msgs).content.strip()
    except Exception as e:
        logger.warning("[MCX:%s] trend LLM unavailable: %s", symbol, e)
        return f"Trend analysis available; LLM summary failed: {e}"
