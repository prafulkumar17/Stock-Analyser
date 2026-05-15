"""
Commodity Orchestrator — LangGraph 7-node pipeline returning a StockReport-shaped
dict so notifier/ledger/brain consume it unchanged. Equity-specific fields
(pe_ratio, roe, ...) are left as None.

A top-level 'commodity_metadata' key adds macro_score, lot_size, lot_unit, tick_size,
instrument_key_active for the brain to surface in PerAssetSnapshot JSON.
"""
import logging
from datetime import datetime
from typing import Optional, TypedDict

from langgraph.graph import StateGraph, END
from src.ai.llm_call_context import set_pipeline_timestamp

from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
from src.agents.commodity.macro_agent import run_macro_analysis
from src.agents.commodity.news_agent_mcx import run_mcx_news_analysis
from src.agents.commodity.research_agent_mcx import run_mcx_research
from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
from src.agents.commodity.trend_agent_mcx import run_mcx_trend_analysis
from src.data.schemas import (
    CompanyOverview, FundamentalAnalysis, NewsSentiment, Recommendation,
    RecommendationType, ResearchBrief, StockReport, TechnicalAnalysis,
    TrendAnalysis,
)
from src.universe_data import load_mcx_universe


logger = logging.getLogger(__name__)


class CommodityState(TypedDict, total=False):
    symbol: str
    symbol_cfg: Optional[dict]
    macro: Optional[dict]
    technical: Optional[dict]
    trend: Optional[dict]
    news: Optional[dict]
    decision: Optional[dict]
    research: Optional[dict]
    error: Optional[str]


def _resolve(state: CommodityState) -> dict:
    raw = state["symbol"].upper().replace("MCX_", "")
    universe = load_mcx_universe()
    cfg = universe.get(raw)
    if cfg is None:
        return {"error": f"Symbol {raw} not in MCX universe", "symbol_cfg": None}
    return {"symbol": raw, "symbol_cfg": cfg.model_dump()}


def _macro(state: CommodityState) -> dict:
    if state.get("error") or not state.get("symbol_cfg"):
        return {"macro": {"score": 5.0, "macro_narrative": ""}}
    try:
        return {"macro": run_macro_analysis(state["symbol"], state["symbol_cfg"])}
    except Exception as e:
        logger.warning("[MCX:%s] macro node error: %s", state.get("symbol"), e)
        return {"macro": {"score": 5.0, "macro_narrative": f"error: {e}"}}


def _technical(state: CommodityState) -> dict:
    if state.get("error") or not state.get("symbol_cfg"):
        return {"technical": {"score": 5.0, "trend": "Unknown",
                              "current_price": None, "atr": None,
                              "history_df": None}}
    try:
        return {"technical": run_mcx_technical_analysis(
            state["symbol"], state["symbol_cfg"])}
    except Exception as e:
        logger.warning("[MCX:%s] technical node error: %s", state.get("symbol"), e)
        return {"technical": {"score": 5.0, "trend": "Unknown",
                              "current_price": None, "atr": None,
                              "history_df": None,
                              "summary": f"error: {e}"}}


def _trend(state: CommodityState) -> dict:
    tech = state.get("technical") or {}
    df = tech.get("history_df")
    if df is None or (hasattr(df, "empty") and df.empty):
        return {"trend": {"trend_direction": "Unknown", "summary": "no history"}}
    try:
        return {"trend": run_mcx_trend_analysis(state["symbol"], df)}
    except Exception as e:
        logger.warning("[MCX:%s] trend node error: %s", state.get("symbol"), e)
        return {"trend": {"trend_direction": "Unknown", "summary": f"error: {e}"}}


def _news(state: CommodityState) -> dict:
    if state.get("error") or not state.get("symbol_cfg"):
        return {"news": {"sentiment": "Neutral", "score": 5.0}}
    try:
        return {"news": run_mcx_news_analysis(state["symbol"], state["symbol_cfg"])}
    except Exception as e:
        logger.warning("[MCX:%s] news node error: %s", state.get("symbol"), e)
        return {"news": {"sentiment": "Neutral", "score": 5.0, "summary": f"error: {e}"}}


def _decision(state: CommodityState) -> dict:
    if state.get("error"):
        return {"decision": {
            "decision": "HOLD",
            "reasoning": state["error"] + " — symbol not in MCX universe.",
            "confidence": 0.0,
            "entry_price": None, "stop_loss": None, "target_price": None,
            "final_score": 5.0,
            "lot_size": None, "lot_unit": None,
        }}
    try:
        return {"decision": run_mcx_decision_analysis(
            symbol=state["symbol"],
            symbol_cfg=state["symbol_cfg"],
            macro=state.get("macro") or {},
            technical=state.get("technical") or {},
            trend=state.get("trend") or {},
            news=state.get("news") or {},
        )}
    except Exception as e:
        logger.exception("[MCX:%s] decision node error", state.get("symbol"))
        return {"decision": {
            "decision": "HOLD", "reasoning": f"decision error: {e}",
            "confidence": 0.0, "entry_price": None, "stop_loss": None,
            "target_price": None, "final_score": 5.0,
            "lot_size": None, "lot_unit": None,
        }}


def _research(state: CommodityState) -> dict:
    decision = (state.get("decision") or {}).get("decision", "HOLD")
    if decision not in ("BUY", "SELL"):
        return {"research": None}
    try:
        return {"research": run_mcx_research(
            symbol=state["symbol"], decision=decision,
            macro=state.get("macro") or {},
            technical=state.get("technical") or {},
            news=state.get("news") or {},
        )}
    except Exception as e:
        logger.warning("[MCX:%s] research node error: %s", state.get("symbol"), e)
        return {"research": None}


def build_commodity_graph():
    g = StateGraph(CommodityState)
    g.add_node("resolve", _resolve)
    g.add_node("macro", _macro)
    g.add_node("technical", _technical)
    g.add_node("trend", _trend)
    g.add_node("news", _news)
    g.add_node("decision", _decision)
    g.add_node("research", _research)
    g.set_entry_point("resolve")
    g.add_edge("resolve", "macro")
    g.add_edge("macro", "technical")
    g.add_edge("technical", "trend")
    g.add_edge("trend", "news")
    g.add_edge("news", "decision")
    g.add_edge("decision", "research")
    g.add_edge("research", END)
    return g.compile()


_GRAPH = None


def run_commodity_analysis(symbol: str) -> dict:
    """Public entry: returns a serializable StockReport-shaped dict."""
    set_pipeline_timestamp(datetime.utcnow())
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_commodity_graph()

    state: CommodityState = {"symbol": symbol}
    final = _GRAPH.invoke(state)
    raw_symbol = (final.get("symbol") or symbol).upper().replace("MCX_", "")
    logger.info(
        "[MCX:%s] pipeline done; verdict=%s score=%s",
        raw_symbol,
        final.get('decision', {}).get('decision', 'HOLD'),
        final.get('decision', {}).get('final_score', 'n/a'),
    )
    return _build_report(final)


def _build_report(state: dict) -> dict:
    cfg = state.get("symbol_cfg") or {}
    tech = state.get("technical") or {}
    macro = state.get("macro") or {}
    trend = state.get("trend") or {}
    news = state.get("news") or {}
    decision = state.get("decision") or {}
    research = state.get("research")

    research_brief = None
    if research:
        research_brief = ResearchBrief(
            moneycontrol_news=research.get("moneycontrol_news", []),
            mc_price_data=research.get("mc_price_data"),
            key_developments=research.get("key_developments", []),
            risks=research.get("risks", []),
            research_summary=research.get("research_summary", ""),
        )

    raw_symbol = (state.get("symbol") or "").upper().replace("MCX_", "")
    report = StockReport(
        company=CompanyOverview(
            ticker=raw_symbol,
            name=cfg.get("name", raw_symbol),
            industry="Commodities",
            sector="Commodities",
            market_cap=None,
        ),
        technical=TechnicalAnalysis(
            trend=tech.get("trend", "Unknown"),
            score=tech.get("score", 5.0),
            rsi=tech.get("rsi"),
            macd_signal=tech.get("macd_signal"),
            sma_50=tech.get("sma_50"),
            sma_200=tech.get("sma_200"),
            atr=tech.get("atr"),
            support=tech.get("support"),
            resistance=tech.get("resistance"),
        ),
        fundamental=FundamentalAnalysis(
            score=macro.get("score", 5.0),
            summary=macro.get("macro_narrative", ""),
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
            entry_price=str(decision.get("entry_price")) if decision.get("entry_price") is not None else None,
            stop_loss=decision.get("stop_loss"),
            target_price=decision.get("target_price"),
            reasoning=decision.get("reasoning", ""),
            final_score=decision.get("final_score", 5.0),
        ),
        research=research_brief,
    )
    out = report.model_dump()
    out["commodity_metadata"] = {
        "macro_score": macro.get("score"),
        "lot_size": cfg.get("lot_size") or decision.get("lot_size"),
        "lot_unit": cfg.get("lot_unit") or decision.get("lot_unit"),
        "tick_size": cfg.get("tick_size"),
        "instrument_key_active": cfg.get("instrument_key_active"),
    }
    return out
