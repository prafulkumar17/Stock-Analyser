"""
Market Data Service — fetches historical prices and real-time quotes.
Primary: yfinance | Secondary: Alpha Vantage API
"""
import os
import yfinance as yf
import pandas as pd
import httpx
from dotenv import load_dotenv

load_dotenv()

ALPHA_VANTAGE_KEY = os.getenv("ALPHA_VANTAGE_API_KEY", "")
ALPHA_VANTAGE_BASE = "https://www.alphavantage.co/query"


def get_historical_prices(ticker: str, period: str = "5y") -> pd.DataFrame:
    """
    Retrieve historical OHLCV data via yfinance.

    Args:
        ticker: Stock ticker (e.g. 'AAPL', 'TCS.NS')
        period: Time range ('1y', '5y', 'max', etc.)

    Returns:
        DataFrame with columns: date, open, high, low, close, volume
    """
    stock = yf.Ticker(ticker)
    hist = stock.history(period=period)

    if hist.empty:
        return pd.DataFrame()

    hist.reset_index(inplace=True)
    hist.rename(columns={
        "Date": "date",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume"
    }, inplace=True)

    return hist[["date", "open", "high", "low", "close", "volume"]]


def get_real_time_quote(ticker: str) -> dict:
    """
    Get the latest quote for a stock via yfinance.
    """
    stock = yf.Ticker(ticker)
    info = stock.info
    return {
        "current_price": info.get("currentPrice") or info.get("regularMarketPrice"),
        "previous_close": info.get("previousClose"),
        "day_high": info.get("dayHigh"),
        "day_low": info.get("dayLow"),
        "volume": info.get("volume"),
        "market_cap": info.get("marketCap"),
    }


def get_alpha_vantage_daily(ticker: str) -> dict:
    """
    Fetch daily price series from Alpha Vantage (fallback / enrichment).
    Requires ALPHA_VANTAGE_API_KEY in .env.
    """
    if not ALPHA_VANTAGE_KEY:
        return {"error": "ALPHA_VANTAGE_API_KEY not configured"}

    params = {
        "function": "TIME_SERIES_DAILY",
        "symbol": ticker,
        "apikey": ALPHA_VANTAGE_KEY,
        "outputsize": "compact",
    }
    try:
        resp = httpx.get(ALPHA_VANTAGE_BASE, params=params, timeout=15)
        return resp.json()
    except Exception as e:
        return {"error": str(e)}
