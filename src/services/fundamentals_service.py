"""
Fundamentals Service — retrieves company financials via yfinance.

FMP (Financial Modeling Prep) was removed: its free tier returns 403 on every
Indian (NSE/BSE) ticker, so it only produced wasted HTTP calls and empty
enrichment for this market. yfinance is the single source.
"""
import yfinance as yf


def get_fundamentals_yfinance(ticker: str) -> dict:
    """
    Retrieve company fundamentals via yfinance.
    """
    stock = yf.Ticker(ticker)
    info = stock.info

    def _get(key, default=None):
        return info.get(key, default)

    return {
        "long_name": _get("longName", "Unknown"),
        "industry": _get("industry", "Unknown"),
        "sector": _get("sector", "Unknown"),
        "market_cap": _get("marketCap"),
        "pe_ratio": _get("trailingPE") or _get("forwardPE"),
        "revenue": _get("totalRevenue"),
        "revenue_growth": _get("revenueGrowth"),
        "earnings_growth": _get("earningsGrowth"),
        "earnings_per_share": _get("trailingEps") or _get("forwardEps"),
        "profit_margin": _get("profitMargins"),
        "operating_margin": _get("operatingMargins"),
        "roe": _get("returnOnEquity"),
        "debt_to_equity": _get("debtToEquity"),
        "free_cash_flow": _get("freeCashflow"),
        "dividend_yield": _get("dividendYield"),
        "book_value": _get("bookValue"),
    }


def get_company_fundamentals(ticker: str) -> dict:
    """Unified fundamentals fetcher — yfinance only (FMP removed)."""
    return get_fundamentals_yfinance(ticker)
