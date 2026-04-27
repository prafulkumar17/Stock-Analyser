"""
Moneycontrol Service — wraps the moneycontrol-api library.
Fetches business news, latest news, and basic stock prices from Moneycontrol.com.

Note: This is an unofficial scraping-based library. All calls are wrapped
in try/except and treated as supplementary data sources.
"""

try:
    from moneycontrol import moneycontrol_api as mc

    HAS_MONEYCONTROL = True
except ImportError:
    HAS_MONEYCONTROL = False


# --- Mapping from NSE/BSE tickers to Moneycontrol shorthands ---
# Moneycontrol uses its own internal symbols that differ from exchange tickers.
# This map covers common Indian stocks; extend as needed.
MC_SYMBOL_MAP = {
    "RELIANCE.NS": "RI",
    "RELIANCE.BO": "RI",
    "TCS.NS": "TCS",
    "TCS.BO": "TCS",
    "HDFCBANK.NS": "HDF01",
    "HDFCBANK.BO": "HDF01",
    "INFY.NS": "IT",
    "INFY.BO": "IT",
    "ITC.NS": "ITC",
    "ITC.BO": "ITC",
    "SBIN.NS": "SBI",
    "SBIN.BO": "SBI",
    "BHARTIARTL.NS": "BA08",
    "ICICIBANK.NS": "ICI02",
    "KOTAKBANK.NS": "KB",
    "LT.NS": "LT",
    "HINDUNILVR.NS": "HU",
    "WIPRO.NS": "WI",
    "AXISBANK.NS": "AB16",
    "BAJFINANCE.NS": "BAF",
    "MARUTI.NS": "MS24",
    "TATAMOTORS.NS": "TM03",
    "TATASTEEL.NS": "TS01",
    "SUNPHARMA.NS": "SP06",
    "ADANIENT.NS": "AE13",
    "HCLTECH.NS": "HC",
    "NTPC.NS": "NTP",
    "POWERGRID.NS": "PG06",
    "ULTRACEMCO.NS": "UC",
    "ASIANPAINT.NS": "AP31",
}


def _resolve_mc_symbol(ticker: str) -> str:
    """
    Convert an exchange ticker (e.g., 'TCS.NS') to a Moneycontrol shorthand.
    Falls back to stripping the exchange suffix.
    """
    if ticker in MC_SYMBOL_MAP:
        return MC_SYMBOL_MAP[ticker]
    # Fallback: strip .NS / .BO suffix and try as-is
    return ticker.replace(".NS", "").replace(".BO", "")


def get_mc_latest_news() -> list:
    """
    Fetch latest news headlines from Moneycontrol.

    Returns:
        list of dicts with keys: title, link, date, news_type
    """
    if not HAS_MONEYCONTROL:
        return []

    try:
        raw = mc.get_latest_news()
        if not raw:
            return []

        # Normalize to a consistent format
        if isinstance(raw, dict):
            raw = [raw]

        articles = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            articles.append({
                "title": item.get("Title:", "") or item.get("title", ""),
                "link": item.get("Link:", "") or item.get("link", ""),
                "date": item.get("Date:", "") or item.get("date", ""),
                "news_type": item.get("NewsType:", "") or item.get("news_type", "Latest News"),
                "source": "Moneycontrol",
            })
        return articles
    except AttributeError:
        # Library's HTML scraper failed (Moneycontrol page structure drifted).
        # Expected and recoverable — fall back to empty.
        return []
    except Exception as e:
        print(f"[MoneycontrolService] get_latest_news error: {e}")
        return []


def get_mc_business_news() -> list:
    """
    Fetch business news headlines from Moneycontrol.

    Returns:
        list of dicts with keys: title, link, date, news_type
    """
    if not HAS_MONEYCONTROL:
        return []

    try:
        raw = mc.get_business_news()
        if not raw:
            return []

        if isinstance(raw, dict):
            raw = [raw]

        articles = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            articles.append({
                "title": item.get("Title:", "") or item.get("title", ""),
                "link": item.get("Link:", "") or item.get("link", ""),
                "date": item.get("Date:", "") or item.get("date", ""),
                "news_type": item.get("NewsType:", "") or item.get("news_type", "Business News"),
                "source": "Moneycontrol",
            })
        return articles
    except AttributeError:
        # Library's HTML scraper failed (Moneycontrol page structure drifted).
        # Expected and recoverable — fall back to empty.
        return []
    except Exception as e:
        print(f"[MoneycontrolService] get_business_news error: {e}")
        return []


def get_mc_all_news() -> list:
    """
    Fetch both latest and business news from Moneycontrol, combined.
    """
    latest = get_mc_latest_news()
    business = get_mc_business_news()

    # Deduplicate by title
    seen = set()
    combined = []
    for article in latest + business:
        title = article.get("title", "")
        if title and title not in seen:
            seen.add(title)
            combined.append(article)

    return combined


def get_mc_price(ticker: str) -> dict:
    """
    Fetch basic price data from Moneycontrol for a given ticker.

    Args:
        ticker: Exchange ticker (e.g., 'TCS.NS') — auto-resolved to MC shorthand.

    Returns:
        dict with price data, or error info if unavailable.
    """
    if not HAS_MONEYCONTROL:
        return {"error": "moneycontrol-api not installed"}

    mc_symbol = _resolve_mc_symbol(ticker)

    try:
        raw = mc.get_basic_price(mc_symbol)
        if not raw:
            return {"error": f"No price data for symbol: {mc_symbol}"}

        return {
            "symbol": mc_symbol,
            "ticker": ticker,
            "price_data": raw,
            "source": "Moneycontrol",
        }
    except Exception as e:
        return {"error": f"Price fetch failed for {mc_symbol}: {e}"}


def search_mc_news(query: str) -> list:
    """
    Search Moneycontrol news for articles matching a query keyword.
    Fetches all available news and filters by keyword match on title.

    Args:
        query: Search keyword (stock name, commodity, etc.)

    Returns:
        list of matching article dicts
    """
    all_news = get_mc_all_news()
    query_lower = query.lower()

    # Also search for common variations
    search_terms = [query_lower]
    # Strip exchange suffixes for broader matching
    clean = query_lower.replace(".ns", "").replace(".bo", "")
    if clean != query_lower:
        search_terms.append(clean)

    matches = []
    for article in all_news:
        title = (article.get("title", "") or "").lower()
        if any(term in title for term in search_terms):
            matches.append(article)

    return matches


def get_mc_news_for_ticker(ticker: str) -> list:
    """
    Convenience: get Moneycontrol news articles relevant to a specific ticker.
    Normalizes output format to match the news_service article schema.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS')

    Returns:
        list of article dicts with: title, summary, source, url, publication_date
    """
    # Try searching by ticker and by company name
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    articles = search_mc_news(clean_name)

    # Convert to the standard article format used by news_service
    normalized = []
    for a in articles:
        normalized.append({
            "title": a.get("title", ""),
            "summary": "",  # Moneycontrol API only provides titles
            "source": "Moneycontrol",
            "url": a.get("link", ""),
            "publication_date": a.get("date", ""),
        })

    return normalized
