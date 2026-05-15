"""
Orchestrator — LangGraph-based workflow that coordinates all agents.
Accepts user query → resolves ticker → runs all agents → research (if BUY/SELL) → returns StockReport.
"""
import json
from datetime import datetime
from typing import TypedDict, Optional
from langgraph.graph import StateGraph, END
from src.ai.llm_call_context import set_pipeline_timestamp

from src.services.fundamentals_service import get_company_fundamentals
from src.agents.fundamental_agent import run_fundamental_analysis
from src.agents.technical_agent import run_technical_analysis
from src.agents.trend_agent import run_trend_analysis
from src.agents.news_agent import run_news_analysis
from src.agents.decision_agent import run_decision_analysis
from src.agents.research_agent import run_research
from src.data.schemas import (
    StockReport, CompanyOverview, TechnicalAnalysis, FundamentalAnalysis,
    TrendAnalysis, NewsSentiment, Recommendation, RecommendationType,
    ResearchBrief,
)


# --- State definition for the LangGraph workflow ---

class AnalysisState(TypedDict):
    """State passed between nodes in the analysis graph."""
    ticker: str
    company_overview: Optional[dict]
    fundamental_result: Optional[dict]
    technical_result: Optional[dict]
    trend_result: Optional[dict]
    news_result: Optional[dict]
    decision_result: Optional[dict]
    research_result: Optional[dict]
    error: Optional[str]


# --- Node functions ---

def resolve_ticker_node(state: AnalysisState) -> dict:
    """Step 1: Resolve ticker and fetch company overview."""
    ticker = state["ticker"]
    try:
        fundamentals = get_company_fundamentals(ticker)
        overview = {
            "ticker": ticker,
            "name": fundamentals.get("long_name", "Unknown"),
            "industry": fundamentals.get("industry", "Unknown"),
            "sector": fundamentals.get("sector", "Unknown"),
            "market_cap": fundamentals.get("market_cap"),
        }
        return {"company_overview": overview}
    except Exception as e:
        return {"error": f"Failed to resolve ticker: {e}"}


def fundamental_node(state: AnalysisState) -> dict:
    """Step 2: Run fundamental analysis."""
    try:
        result = run_fundamental_analysis(state["ticker"])
        return {"fundamental_result": result}
    except Exception as e:
        return {"fundamental_result": {"score": 5.0, "summary": f"Error: {e}"}}


def technical_node(state: AnalysisState) -> dict:
    """Step 3: Run technical analysis."""
    try:
        result = run_technical_analysis(state["ticker"])
        return {"technical_result": result}
    except Exception as e:
        return {"technical_result": {"score": 5.0, "trend": "Unknown", "summary": f"Error: {e}"}}


def trend_node(state: AnalysisState) -> dict:
    """Step 4: Run trend analysis."""
    try:
        result = run_trend_analysis(state["ticker"])
        return {"trend_result": result}
    except Exception as e:
        return {"trend_result": {"trend_direction": "Unknown", "summary": f"Error: {e}"}}


def news_node(state: AnalysisState) -> dict:
    """Step 5: Run news analysis."""
    try:
        result = run_news_analysis(state["ticker"])
        return {"news_result": result}
    except Exception as e:
        return {"news_result": {"score": 5.0, "sentiment": "Neutral", "summary": f"Error: {e}"}}


def decision_node(state: AnalysisState) -> dict:
    """Step 6: Run decision analysis combining all results."""
    try:
        result = run_decision_analysis(
            ticker=state["ticker"],
            fundamental_result=state.get("fundamental_result", {}),
            technical_result=state.get("technical_result", {}),
            trend_result=state.get("trend_result", {}),
            news_result=state.get("news_result", {}),
        )
        return {"decision_result": result}
    except Exception as e:
        return {"decision_result": {"decision": "HOLD", "reasoning": f"Error: {e}", "final_score": 5.0}}


def research_node(state: AnalysisState) -> dict:
    """Step 7: Post-decision research — fetch Moneycontrol data for BUY/SELL decisions."""
    decision = state.get("decision_result", {})
    decision_type = decision.get("decision", "HOLD")

    if decision_type in ("BUY", "SELL"):
        print(f"\n  [research] Running Moneycontrol research for {decision_type} recommendation...")
        try:
            result = run_research(
                ticker=state["ticker"],
                decision=decision_type,
                reasoning=decision.get("reasoning", ""),
            )
            return {"research_result": result}
        except Exception as e:
            print(f"  Research failed: {e}")
            return {"research_result": {"research_summary": f"Research unavailable: {e}"}}
    else:
        print(f"\n  [research] Skipping (decision is {decision_type})")
        return {"research_result": None}


def should_continue(state: AnalysisState) -> str:
    """Check if we should continue after ticker resolution."""
    if state.get("error"):
        return END
    return "run_agents"


# --- Build the LangGraph workflow ---

def build_analysis_graph() -> StateGraph:
    """Construct the LangGraph workflow for stock analysis."""
    workflow = StateGraph(AnalysisState)

    # Add nodes
    workflow.add_node("resolve_ticker", resolve_ticker_node)
    workflow.add_node("fundamental_analysis", fundamental_node)
    workflow.add_node("technical_analysis", technical_node)
    workflow.add_node("trend_analysis", trend_node)
    workflow.add_node("news_analysis", news_node)
    workflow.add_node("decision", decision_node)
    workflow.add_node("research", research_node)

    # Set entry point
    workflow.set_entry_point("resolve_ticker")

    # Sequential pipeline: resolve → fundamental → technical → trend → news → decision → research → END
    workflow.add_edge("resolve_ticker", "fundamental_analysis")
    workflow.add_edge("fundamental_analysis", "technical_analysis")
    workflow.add_edge("technical_analysis", "trend_analysis")
    workflow.add_edge("trend_analysis", "news_analysis")
    workflow.add_edge("news_analysis", "decision")
    workflow.add_edge("decision", "research")
    workflow.add_edge("research", END)

    return workflow.compile()


_ANALYSIS_GRAPH = None


# --- Public API ---

def run_analysis(ticker: str) -> dict:
    """
    Execute the full stock analysis pipeline.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS', 'AAPL')

    Returns:
        dict: Complete analysis report (serialized StockReport)
    """
    set_pipeline_timestamp(datetime.utcnow())
    global _ANALYSIS_GRAPH
    if _ANALYSIS_GRAPH is None:
        _ANALYSIS_GRAPH = build_analysis_graph()
    graph = _ANALYSIS_GRAPH

    initial_state: AnalysisState = {
        "ticker": ticker,
        "company_overview": None,
        "fundamental_result": None,
        "technical_result": None,
        "trend_result": None,
        "news_result": None,
        "decision_result": None,
        "research_result": None,
        "error": None,
    }

    print(f"\n{'='*60}")
    print(f"  Starting Full Analysis for: {ticker}")
    print(f"{'='*60}\n")

    # Run the graph
    final_state = graph.invoke(initial_state)

    if final_state.get("error"):
        return {"error": final_state["error"]}

    # Build structured report
    report = _build_report(final_state)
    return report


def _build_report(state: dict) -> dict:
    """Convert the final state into a structured StockReport dict."""
    overview = state.get("company_overview", {})
    fund = state.get("fundamental_result", {})
    tech = state.get("technical_result", {})
    trend = state.get("trend_result", {})
    news = state.get("news_result", {})
    decision = state.get("decision_result", {})
    research = state.get("research_result")

    try:
        # Build research brief if available
        research_brief = None
        if research:
            research_brief = ResearchBrief(
                moneycontrol_news=research.get("moneycontrol_news", []),
                mc_price_data=research.get("mc_price_data"),
                key_developments=research.get("key_developments", []),
                risks=research.get("risks", []),
                research_summary=research.get("research_summary", ""),
            )

        report = StockReport(
            company=CompanyOverview(
                ticker=overview.get("ticker", ""),
                name=overview.get("name", "Unknown"),
                industry=overview.get("industry", "Unknown"),
                sector=overview.get("sector", "Unknown"),
                market_cap=overview.get("market_cap"),
            ),
            technical=TechnicalAnalysis(
                trend=tech.get("trend", "Unknown"),
                score=tech.get("score", 5.0),
                rsi=tech.get("rsi"),
                macd_signal=tech.get("macd_signal"),
                sma_50=tech.get("sma_50"),
                sma_200=tech.get("sma_200"),
                bollinger_upper=tech.get("bollinger_upper"),
                bollinger_lower=tech.get("bollinger_lower"),
                atr=tech.get("atr"),
                volume_trend=tech.get("volume_trend"),
                support=tech.get("support"),
                resistance=tech.get("resistance"),
            ),
            fundamental=FundamentalAnalysis(
                score=fund.get("score", 5.0),
                pe_ratio=fund.get("pe_ratio"),
                revenue_growth=fund.get("revenue_growth"),
                net_profit_growth=fund.get("net_profit_growth"),
                roe=fund.get("roe"),
                debt_to_equity=fund.get("debt_to_equity"),
                free_cash_flow=fund.get("free_cash_flow"),
                operating_margin=fund.get("operating_margin"),
                summary=fund.get("summary", ""),
            ),
            trend=TrendAnalysis(
                cagr_5y=trend.get("cagr_5y"),
                historical_volatility=trend.get("historical_volatility"),
                max_drawdown=trend.get("max_drawdown"),
                trend_direction=trend.get("trend_direction", "Unknown"),
                trend_strength=trend.get("trend_strength"),
                summary=trend.get("summary", ""),
            ),
            news=NewsSentiment(
                sentiment=news.get("sentiment", "Neutral"),
                score=news.get("score", 5.0),
                positive_count=news.get("positive_count", 0),
                negative_count=news.get("negative_count", 0),
                neutral_count=news.get("neutral_count", 0),
                key_headlines=news.get("key_headlines", []),
                catalysts=news.get("catalysts", []),
                summary=news.get("summary", ""),
            ),
            recommendation=Recommendation(
                decision=RecommendationType(decision.get("decision", "HOLD")),
                confidence=decision.get("confidence", 50.0),
                entry_price=str(decision.get("entry_price", "")) if decision.get("entry_price") else None,
                stop_loss=decision.get("stop_loss") if isinstance(decision.get("stop_loss"), (int, float)) else None,
                target_price=decision.get("target_price") if isinstance(decision.get("target_price"), (int, float)) else None,
                reasoning=decision.get("reasoning", ""),
                final_score=decision.get("final_score", 5.0),
            ),
            research=research_brief,
        )
        return report.model_dump()
    except Exception as e:
        # Fallback: return raw data if Pydantic validation fails
        return {
            "company": overview,
            "technical": tech,
            "fundamental": fund,
            "trend": trend,
            "news": news,
            "recommendation": decision,
            "research": research,
            "validation_error": str(e),
        }


if __name__ == "__main__":
    result = run_analysis("RELIANCE.NS")
    print(json.dumps(result, indent=2, default=str))
