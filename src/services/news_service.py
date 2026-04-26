"""
News Service — fetches financial news for a given stock.
Primary: Finnhub | Secondary: NewsAPI | Tertiary: Moneycontrol | Fallback: yfinance
"""
import os
from datetime import datetime, timedelta
import yfinance as yf
import httpx
from dotenv import load_dotenv
from src.services.moneycontrol_service import get_mc_news_for_ticker

load_dotenv()

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")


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


def get_news_newsapi(query: str, days_back: int = 30) -> list:
    """
    Fetch news articles from NewsAPI.
    """
    if not NEWS_API_KEY:
        return []

    from_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        resp = httpx.get(
            "https://newsapi.org/v2/everything",
            params={
                "q": f"{query} stock",
                "from": from_date,
                "sortBy": "relevancy",
                "pageSize": 20,
                "apiKey": NEWS_API_KEY,
            },
            timeout=15,
        )
        data = resp.json()
        articles = data.get("articles", [])

        return [
            {
                "title": a.get("title", ""),
                "summary": a.get("description", ""),
                "source": a.get("source", {}).get("name", ""),
                "url": a.get("url", ""),
                "publication_date": a.get("publishedAt", ""),
            }
            for a in articles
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
    Unified news fetcher. Tries Finnhub → NewsAPI → Moneycontrol → yfinance fallback.
    """
    # Try Finnhub first
    articles = get_news_finnhub(ticker, days_back)
    if articles:
        return articles

    # Try NewsAPI
    # Use a cleaner query string (strip exchange suffix)
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    articles = get_news_newsapi(clean_name, days_back)
    if articles:
        return articles

    # Try Moneycontrol
    articles = get_mc_news_for_ticker(ticker)
    if articles:
        return articles

    # Fallback to yfinance
    return get_news_yfinance(ticker, days_back)
