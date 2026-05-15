"""
Trend Analysis Agent — analyzes long-term market structure.
Evaluates 5-year CAGR, volatility, drawdowns, and trend strength.
"""
from src.services.market_data_service import get_historical_prices
from src.analysis.trend_analysis import compute_trend_analysis
from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


TREND_SYSTEM_PROMPT = """You are a market strategist analyzing long-term stock trends.
Given trend metrics including CAGR, volatility, drawdowns, and trend direction,
provide a concise summary of the stock's long-term behavior and what this means
for an investor. Be specific about numbers and time periods."""


def run_trend_analysis(ticker: str, period: str = "5y") -> dict:
    """
    Execute long-term trend analysis for a stock.

    Returns:
        dict with: cagr_5y, historical_volatility, max_drawdown,
                   trend_direction, trend_strength, summary
    """
    # Step 1: Fetch historical prices
    price_df = get_historical_prices(ticker, period=period)
    if price_df.empty:
        return {"error": "No price data available"}

    # Step 2: Compute trend metrics
    trend_data = compute_trend_analysis(price_df)
    if "error" in trend_data:
        return trend_data

    # Step 3: LLM summary
    summary = _generate_llm_summary(ticker, trend_data)

    return {
        "cagr_5y": trend_data.get("cagr_5y"),
        "historical_volatility": trend_data.get("historical_volatility"),
        "max_drawdown": trend_data.get("max_drawdown"),
        "trend_direction": trend_data.get("trend_direction", "Unknown"),
        "trend_strength": trend_data.get("trend_strength", "Unknown"),
        "major_drawdowns_count": trend_data.get("major_drawdowns_count", 0),
        "avg_correction_cycle_months": trend_data.get("avg_correction_cycle_months"),
        "summary": summary,
    }


def _generate_llm_summary(ticker: str, trend_data: dict) -> str:
    """Use LLM to generate a human-readable trend summary."""
    try:
        llm = get_llm()
        metrics_text = "\n".join(
            f"  {k}: {v}" for k, v in trend_data.items() if v is not None
        )
        prompt = f"""Analyze the long-term trend for {ticker}:
{metrics_text}

Provide a 2-3 sentence summary of the stock's long-term trend behavior
and what it suggests for investors."""

        messages = [
            SystemMessage(content=TREND_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="trend_agent",
            call_purpose="trend summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
