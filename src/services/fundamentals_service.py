"""
Fundamentals Service — retrieves company financials.
Primary: yfinance | Secondary: Financial Modeling Prep (FMP)
"""
import os
import yfinance as yf
import httpx
from dotenv import load_dotenv

load_dotenv()

FMP_API_KEY = os.getenv("FMP_API_KEY", "")
FMP_BASE = "https://financialmodelingprep.com/api/v3"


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


def get_fundamentals_fmp(ticker: str) -> dict:
    """
    Retrieve company profile and financial ratios from Financial Modeling Prep.
    Requires FMP_API_KEY in .env.
    """
    if not FMP_API_KEY:
        return {"error": "FMP_API_KEY not configured"}

    try:
        profile_resp = httpx.get(
            f"{FMP_BASE}/profile/{ticker}",
            params={"apikey": FMP_API_KEY},
            timeout=15,
        )
        profile = profile_resp.json()

        ratios_resp = httpx.get(
            f"{FMP_BASE}/ratios/{ticker}",
            params={"apikey": FMP_API_KEY, "limit": 1},
            timeout=15,
        )
        ratios = ratios_resp.json()

        result = {}
        if profile and isinstance(profile, list) and len(profile) > 0:
            p = profile[0]
            result.update({
                "long_name": p.get("companyName"),
                "industry": p.get("industry"),
                "sector": p.get("sector"),
                "market_cap": p.get("mktCap"),
                "description": p.get("description"),
            })
        if ratios and isinstance(ratios, list) and len(ratios) > 0:
            r = ratios[0]
            result.update({
                "pe_ratio": r.get("peRatioTTM") or r.get("priceEarningsRatio"),
                "roe": r.get("returnOnEquity"),
                "debt_to_equity": r.get("debtEquityRatio"),
                "operating_margin": r.get("operatingProfitMargin"),
            })
        return result

    except Exception as e:
        return {"error": str(e)}


def get_company_fundamentals(ticker: str) -> dict:
    """
    Unified fundamentals fetcher. Uses yfinance as primary, enriches with FMP if available.
    """
    data = get_fundamentals_yfinance(ticker)

    # Enrich with FMP if key is available
    if FMP_API_KEY:
        fmp_data = get_fundamentals_fmp(ticker)
        if "error" not in fmp_data:
            # Fill in any missing fields from FMP
            for key, value in fmp_data.items():
                if key not in data or data[key] is None:
                    data[key] = value

    return data
