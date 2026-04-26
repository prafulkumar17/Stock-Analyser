"""
Stock Routes — API endpoints for stock analysis and research.
"""
import json
from fastapi import APIRouter, HTTPException
from src.agents.orchestrator import run_analysis
from src.agents.market_scanner import MarketScanner
from src.agents.research_agent import run_research, run_commodity_research
from src.data.database import SessionLocal, StockAnalysis

router = APIRouter(prefix="/stock", tags=["Stock Analysis"])


@router.post("/analyze/{ticker}")
async def analyze_stock(ticker: str):
    """
    Run a full stock analysis pipeline on a given ticker.

    Returns a complete report with technical, fundamental, trend,
    news analysis, a final BUY/HOLD/SELL recommendation,
    and Moneycontrol research for BUY/SELL recommendations.
    """
    try:
        report = run_analysis(ticker)

        if "error" in report:
            raise HTTPException(status_code=400, detail=report["error"])

        # Save to database
        _save_analysis(ticker, report)

        return report

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scan")
async def scan_market(tickers: list[str] = None):
    """
    Run the market scanner on a list of tickers.
    If no tickers provided, uses a default Indian stock universe.
    """
    if not tickers:
        tickers = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS"]

    try:
        scanner = MarketScanner(tickers)
        results = scanner.run_scan()
        return {"results": results, "count": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/research/{ticker}")
async def research_stock(ticker: str):
    """
    Run standalone Moneycontrol research for a stock ticker.
    Fetches Moneycontrol news, price data, and produces an LLM research brief
    with key developments and risks.
    """
    try:
        result = run_research(
            ticker=ticker,
            decision="RESEARCH",
            reasoning="Standalone research request",
        )
        return {
            "ticker": ticker,
            "research": result,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/research/commodity/{commodity}")
async def research_commodity(commodity: str):
    """
    Research a commodity using Moneycontrol news.
    Fetches relevant news and produces an LLM research brief.

    Examples: Gold, Silver, Crude Oil, Natural Gas, Copper
    """
    try:
        result = run_commodity_research(commodity)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _save_analysis(ticker: str, report: dict):
    """Save analysis results to the database."""
    db = SessionLocal()
    try:
        rec = report.get("recommendation", {})
        company = report.get("company", {})
        tech = report.get("technical", {})
        research = report.get("research")

        analysis = StockAnalysis(
            ticker=ticker,
            company_name=company.get("name"),
            industry=company.get("industry"),
            sector=company.get("sector"),
            technical_score=tech.get("score"),
            fundamental_score=report.get("fundamental", {}).get("score"),
            news_score=report.get("news", {}).get("score"),
            final_score=rec.get("final_score"),
            trend=tech.get("trend"),
            recommendation=rec.get("decision"),
            confidence=rec.get("confidence"),
            reasoning=rec.get("reasoning"),
            entry_price=str(rec.get("entry_price", "")),
            stop_loss=rec.get("stop_loss") if isinstance(rec.get("stop_loss"), (int, float)) else None,
            target_price=rec.get("target_price") if isinstance(rec.get("target_price"), (int, float)) else None,
            report_json=json.dumps(report, default=str),
            research_json=json.dumps(research, default=str) if research else None,
        )
        db.add(analysis)
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"Failed to save analysis: {e}")
    finally:
        db.close()
