"""
Fundamental Analysis Agent — evaluates financial strength and produces a score 0-10.
Uses LangChain + Gemini for LLM-powered reasoning.
"""
from src.services.fundamentals_service import get_company_fundamentals
from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


FUNDAMENTAL_SYSTEM_PROMPT = """You are a financial analyst specializing in fundamental analysis.
Given company financial metrics, evaluate the financial strength and produce:
1. A fundamental score from 0 to 10
2. A brief summary of strengths and weaknesses

Scoring guide:
- Revenue growth > 10%: Strong (add 2 points)
- Profit margin > 15%: Healthy (add 2 points)
- ROE > 15%: Efficient (add 1 point)
- Debt to equity < 50: Stable (add 1 point)
- Free cash flow positive: Good (add 1 point)
- Base score starts at 5

Return your response in this exact format:
SCORE: [number 0-10]
SUMMARY: [brief analysis]"""


def run_fundamental_analysis(ticker: str) -> dict:
    """
    Execute fundamental analysis for a stock.

    Returns:
        dict with keys: score, pe_ratio, revenue_growth, net_profit_growth,
              roe, debt_to_equity, free_cash_flow, operating_margin, summary
    """
    # Step 1: Fetch raw fundamental data
    fundamentals = get_company_fundamentals(ticker)

    # Step 2: Compute a rule-based score
    score = _compute_fundamental_score(fundamentals)

    # Step 3: Generate LLM summary
    summary = _generate_llm_summary(ticker, fundamentals, score)

    return {
        "score": score,
        "pe_ratio": fundamentals.get("pe_ratio"),
        "revenue_growth": fundamentals.get("revenue_growth"),
        "net_profit_growth": fundamentals.get("earnings_growth"),
        "roe": fundamentals.get("roe"),
        "debt_to_equity": fundamentals.get("debt_to_equity"),
        "free_cash_flow": fundamentals.get("free_cash_flow"),
        "operating_margin": fundamentals.get("operating_margin"),
        "profit_margin": fundamentals.get("profit_margin"),
        "summary": summary,
        "raw_data": fundamentals,
    }


def _compute_fundamental_score(data: dict) -> float:
    """Rule-based fundamental scoring (0-10)."""
    score = 5.0

    # Growth
    rev_growth = data.get("revenue_growth")
    if rev_growth is not None:
        if rev_growth > 0.10:
            score += 2
        elif rev_growth > 0:
            score += 1
        else:
            score -= 1

    # Profitability
    margin = data.get("profit_margin")
    if margin is not None:
        if margin > 0.15:
            score += 2
        elif margin > 0.05:
            score += 1
        else:
            score -= 1

    # ROE
    roe = data.get("roe")
    if roe is not None:
        if roe > 0.15:
            score += 1
        elif roe < 0:
            score -= 1

    # Stability
    dte = data.get("debt_to_equity")
    if dte is not None:
        try:
            dte = float(dte)
            if dte < 50:
                score += 1
            elif dte > 150:
                score -= 1
        except (ValueError, TypeError):
            pass

    # Free cash flow
    fcf = data.get("free_cash_flow")
    if fcf is not None and fcf > 0:
        score += 0.5

    return round(max(0.0, min(10.0, score)), 1)


def _generate_llm_summary(ticker: str, data: dict, score: float) -> str:
    """Use LLM to generate a human-readable fundamental summary."""
    try:
        llm = get_llm()
        metrics_text = "\n".join(
            f"  {k}: {v}" for k, v in data.items()
            if v is not None and k not in ("long_name", "industry", "sector")
        )
        prompt = f"""Analyze the fundamentals for {ticker}:
{metrics_text}

Rule-based score: {score}/10

Provide a 2-3 sentence summary of the company's financial health."""

        messages = [
            SystemMessage(content=FUNDAMENTAL_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="fundamental_agent",
            call_purpose="fundamental summary",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
