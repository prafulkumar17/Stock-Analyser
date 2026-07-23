"""
News Service — fetches financial news for a given stock.
Primary: Finnhub (live) | Secondary: Moneycontrol | Fallback: yfinance

NewsAPI was removed: its free tier delays articles by 24h and caps at 100/day,
so it only added stale, rate-limited data behind Finnhub's live feed. Finnhub
(free, real-time) is the primary source.
"""
import os
from datetime import datetime, timedelta
import yfinance as yf
import httpx
from dotenv import load_dotenv
from src.services.moneycontrol_service import get_mc_news_for_ticker

load_dotenv()

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")


def get_news_finnhub(ticker: str, days_back: int = 30) -> list:
    """
    Fetch company news from Finnhub.
    """
    if not FINNHUB_API_KEY:
        return []

    today = datetime.now().strftime("%Y-%m-%d")
    from_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        resp = httpx.get(
            "https://finnhub.io/api/v1/company-news",
            params={
                "symbol": ticker.replace(".NS", "").replace(".BO", ""),
                "from": from_date,
                "to": today,
                "token": FINNHUB_API_KEY,
            },
            timeout=15,
        )
        articles = resp.json()
        if not isinstance(articles, list):
            return []

        return [
            {
                "title": a.get("headline", ""),
                "summary": a.get("summary", ""),
                "source": a.get("source", ""),
                "url": a.get("url", ""),
                "publication_date": datetime.fromtimestamp(
                    a.get("datetime", 0)
                ).strftime("%Y-%m-%d %H:%M:%S"),
            }
            for a in articles[:20]  # Limit to 20 articles
        ]
    except Exception:
        return []


def get_news_yfinance(ticker: str, days_back: int = 30) -> list:
    """
    Fallback: fetch news from yfinance.
    """
    stock = yf.Ticker(ticker)
    news = stock.news
    cutoff = datetime.now() - timedelta(days=days_back)

    results = []
    for item in news:
        try:
            pub_date = datetime.fromtimestamp(item.get("providerPublishTime", 0))
            if pub_date >= cutoff:
                results.append({
                    "title": item.get("title", ""),
                    "summary": item.get("summary", ""),
                    "source": item.get("publisher", ""),
                    "url": item.get("link", ""),
                    "publication_date": pub_date.strftime("%Y-%m-%d %H:%M:%S"),
                })
        except Exception:
            continue
    return results


def get_company_news(ticker: str, days_back: int = 30) -> list:
    """
    Unified news fetcher. Tries Finnhub (live) → Moneycontrol → yfinance fallback.
    """
    # Try Finnhub first (real-time, free)
    articles = get_news_finnhub(ticker, days_back)
    if articles:
        return articles

    # Try Moneycontrol
    articles = get_mc_news_for_ticker(ticker)
    if articles:
        return articles

    # Fallback to yfinance
    return get_news_yfinance(ticker, days_back)
