"""
Analysis Routes — individual analysis endpoints for technical, fundamental, and news data.
"""
from fastapi import APIRouter, HTTPException
from src.agents.technical_agent import run_technical_analysis
from src.agents.fundamental_agent import run_fundamental_analysis
from src.agents.trend_agent import run_trend_analysis
from src.agents.news_agent import run_news_analysis
from src.services.moneycontrol_service import search_mc_news, get_mc_all_news

router = APIRouter(prefix="/analysis", tags=["Individual Analysis"])


@router.get("/technical/{ticker}")
async def get_technical(ticker: str, period: str = "5y"):
    """
    Get technical indicators and analysis for a stock.
    """
    try:
        result = run_technical_analysis(ticker, period=period)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/fundamental/{ticker}")
async def get_fundamental(ticker: str):
    """
    Get fundamental analysis for a stock.
    """
    try:
        result = run_fundamental_analysis(ticker)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/trend/{ticker}")
async def get_trend(ticker: str, period: str = "5y"):
    """
    Get long-term trend analysis for a stock.
    """
    try:
        result = run_trend_analysis(ticker, period=period)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/news/{ticker}")
async def get_news(ticker: str, days_back: int = 30):
    """
    Get news analysis and sentiment for a stock.
    """
    try:
        result = run_news_analysis(ticker, days_back=days_back)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/moneycontrol/{query}")
async def get_moneycontrol_news(query: str):
    """
    Search Moneycontrol news for a stock or commodity keyword.
    Returns matching articles from latest and business news.

    Examples: /analysis/moneycontrol/Reliance, /analysis/moneycontrol/Gold
    """
    try:
        results = search_mc_news(query)

        # If no specific matches, return all available news
        if not results:
            results = get_mc_all_news()
            return {
                "query": query,
                "matched": False,
                "message": f"No specific matches for '{query}'. Returning all available Moneycontrol news.",
                "articles": results[:20],
                "count": len(results[:20]),
            }

        return {
            "query": query,
            "matched": True,
            "articles": results,
            "count": len(results),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
