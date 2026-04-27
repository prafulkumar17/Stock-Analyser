"""
NSE option chain client for NIFTY + BankNIFTY index options.

Endpoint: GET https://www.nseindia.com/api/option-chain-indices?symbol=<NIFTY|BANKNIFTY>
NSE requires browser-style headers (else 401).

Cache: per (underlying, today) — first call hits NSE, subsequent same-day calls
return cached data. The cache stores the raw response dict.

Failures (401, network errors, malformed) return None / [] — never raise.
"""
from datetime import date, datetime
from typing import Optional

import httpx


NSE_BASE = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (StockBrain/1.0)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/option-chain",
}

_CACHE: dict[tuple[str, date], dict] = {}


def get_chain(underlying: str) -> Optional[dict]:
    """Fetch the full option chain. Cached per (underlying, today)."""
    today = date.today()
    cache_key = (underlying, today)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    try:
        resp = httpx.get(
            f"{NSE_BASE}/api/option-chain-indices",
            params={"symbol": underlying},
            headers=NSE_HEADERS,
            timeout=15.0,
        )
        if resp.status_code != 200:
            print(f"[chain_fetcher] {underlying} got status {resp.status_code}")
            return None
        data = resp.json()
    except Exception as e:
        print(f"[chain_fetcher] {underlying} fetch failed: {e}")
        return None

    _CACHE[cache_key] = data
    return data


def get_underlying_spot(underlying: str) -> Optional[float]:
    """Current spot value of the underlying index."""
    chain = get_chain(underlying)
    if not chain:
        return None
    try:
        return float(chain["records"]["underlyingValue"])
    except (KeyError, ValueError, TypeError):
        return None


def get_available_expiries(underlying: str) -> list[date]:
    """Available expiry dates, sorted ascending. Empty list on failure."""
    chain = get_chain(underlying)
    if not chain:
        return []
    raw = chain.get("records", {}).get("expiryDates", []) or []
    parsed: list[date] = []
    for s in raw:
        # NSE returns expiry in 'YYYY-MM-DD' or sometimes 'DD-MMM-YYYY'
        try:
            parsed.append(datetime.strptime(s, "%Y-%m-%d").date())
        except ValueError:
            try:
                parsed.append(datetime.strptime(s, "%d-%b-%Y").date())
            except ValueError:
                continue
    return sorted(parsed)


def get_option_premium(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[float]:
    """
    Last traded price for a specific contract.
    `option_type` is 'CE' or 'PE'. Returns None if contract not in chain.
    """
    chain = get_chain(underlying)
    if not chain:
        return None
    rows = chain.get("records", {}).get("data", []) or []
    for row in rows:
        if row.get("strikePrice") != strike:
            continue
        # Match expiry (try both formats)
        row_expiry_str = row.get("expiryDate", "")
        try:
            row_expiry = datetime.strptime(row_expiry_str, "%Y-%m-%d").date()
        except ValueError:
            try:
                row_expiry = datetime.strptime(row_expiry_str, "%d-%b-%Y").date()
            except ValueError:
                continue
        if row_expiry != expiry:
            continue
        leg = row.get(option_type)
        if not leg:
            return None
        price = leg.get("lastPrice")
        if price is None:
            return None
        try:
            return float(price)
        except (ValueError, TypeError):
            return None
    return None
