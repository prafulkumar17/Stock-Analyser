"""
Upstox broker REST client.

Reads UPSTOX_ACCESS_TOKEN from env on each call (so a refresh during a
running process is picked up without restart). All endpoints return
parsed JSON dict / float / list-of-date on success, or None / [] on
any failure (HTTP non-2xx, network error, malformed JSON, missing token).
Never raises.
"""
import logging
import os
from datetime import date, datetime, timedelta
from typing import Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
import pandas as pd


logger = logging.getLogger(__name__)


def _base_url() -> str:
    return os.environ.get("UPSTOX_BASE_URL", "https://api.upstox.com")


def _headers() -> Optional[dict]:
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if not token:
        logger.warning("[upstox_client] no access token — run upstox_login")
        return None
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Api-Version": "2.0",
    }


def _sandbox_base_url() -> str:
    return os.environ.get("UPSTOX_SANDBOX_BASE_URL", "https://api-sandbox.upstox.com")


def _sandbox_headers() -> Optional[dict]:
    token = os.environ.get("UPSTOX_SANDBOX_ACCESS_TOKEN", "").strip()
    if not token:
        logger.warning("[upstox_client] no sandbox access token — UPSTOX_SANDBOX_ACCESS_TOKEN not set")
        return None
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Api-Version": "2.0",
    }


def get_chain_for_expiry(instrument_key: str, expiry: date) -> Optional[dict]:
    """
    GET /v2/option/chain?instrument_key=...&expiry_date=YYYY-MM-DD
    Returns parsed JSON dict (Upstox shape) or None on any failure.
    """
    headers = _headers()
    if headers is None:
        return None
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/option/chain",
            params={"instrument_key": instrument_key,
                    "expiry_date": expiry.isoformat()},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return None
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/option/chain status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        return resp.json()
    except Exception as e:
        logger.warning("[upstox_client] /v2/option/chain failed: %s", e)
        return None


def get_spot(instrument_key: str) -> Optional[float]:
    """
    GET /v2/market-quote/ltp?instrument_key=...
    Returns last-traded price as float or None on any failure.

    Note: Upstox returns the instrument key with ':' separator in the
    response data dict, even when the request used '|'. We extract by
    grabbing the single value of `data` rather than keying by name.
    """
    headers = _headers()
    if headers is None:
        return None
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/market-quote/ltp",
            params={"instrument_key": instrument_key},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return None
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/market-quote/ltp status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        data = resp.json().get("data", {})
        if not data:
            return None
        # Take the only value (we asked for one instrument)
        first = next(iter(data.values()))
        price = first.get("last_price")
        return float(price) if price is not None else None
    except Exception as e:
        logger.warning("[upstox_client] /v2/market-quote/ltp failed: %s", e)
        return None


_IST = ZoneInfo("Asia/Kolkata")


def get_historical_candles(
    instrument_key: str,
    interval: str = "day",
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
) -> pd.DataFrame:
    """
    GET /v2/historical-candle/{instrument_key}/{interval}/{to_date}/{from_date}

    Defaults: interval='day', from_date = today - 90, to_date = today.

    Returns a DataFrame indexed by tz-aware Asia/Kolkata datetime (ascending),
    with columns [open, high, low, close, volume, oi]. Returns an empty
    DataFrame on any failure. Never raises.
    """
    if to_date is None:
        to_date = date.today()
    if from_date is None:
        from_date = to_date - timedelta(days=90)

    headers = _headers()
    if headers is None:
        return pd.DataFrame()

    encoded_key = quote(instrument_key, safe="")
    url = (f"{_base_url()}/v2/historical-candle/"
           f"{encoded_key}/{interval}/"
           f"{to_date.isoformat()}/{from_date.isoformat()}")
    try:
        resp = httpx.get(url, headers=headers, timeout=15.0)
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return pd.DataFrame()
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/historical-candle %s status=%s body=%s",
                instrument_key, resp.status_code, resp.text[:200],
            )
            return pd.DataFrame()
        candles = (resp.json().get("data") or {}).get("candles") or []
        if not candles:
            logger.warning(
                "[upstox_client] /v2/historical-candle %s empty candles",
                instrument_key,
            )
            return pd.DataFrame()
    except Exception as e:
        logger.warning(
            "[upstox_client] /v2/historical-candle %s failed: %s",
            instrument_key, e,
        )
        return pd.DataFrame()

    df = pd.DataFrame(
        candles,
        columns=["ts", "open", "high", "low", "close", "volume", "oi"],
    )
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(_IST)
    df = df.set_index("ts").sort_index()
    for col in ("open", "high", "low", "close", "volume", "oi"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df[["open", "high", "low", "close", "volume", "oi"]]


def get_expiries(instrument_key: str) -> list[date]:
    """
    GET /v2/option/contract?instrument_key=...
    Returns sorted unique expiry dates. Empty list on any failure.

    The endpoint returns one row per (expiry, strike, CE|PE) so we dedupe.
    Rows with unparseable expiry strings are silently skipped.
    """
    headers = _headers()
    if headers is None:
        return []
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/option/contract",
            params={"instrument_key": instrument_key},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return []
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/option/contract status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return []
        rows = resp.json().get("data", []) or []
        seen: set[date] = set()
        for row in rows:
            s = row.get("expiry", "")
            try:
                seen.add(datetime.strptime(s, "%Y-%m-%d").date())
            except (ValueError, TypeError):
                continue
        return sorted(seen)
    except Exception as e:
        logger.warning("[upstox_client] /v2/option/contract failed: %s", e)
        return []


def place_order(
    instrument_key: str,
    quantity: int,
    transaction_type: str,
    *,
    product: str = "I",
    order_type: str = "MARKET",
    validity: str = "DAY",
) -> Optional[dict]:
    """
    POST /v2/order/place — places a single order against the sandbox endpoint.

    Returns the parsed response dict on HTTP 2xx, or None on any failure
    (no token, network error, non-2xx, malformed JSON). Never raises.

    Used by paper_broker.mirror_open / mirror_close. Always targets the
    sandbox endpoint (UPSTOX_SANDBOX_BASE_URL / UPSTOX_SANDBOX_ACCESS_TOKEN)
    so that live data-fetching credentials are never affected.
    """
    headers = _sandbox_headers()
    if headers is None:
        return None
    body = {
        "instrument_token": instrument_key,
        "quantity": quantity,
        "transaction_type": transaction_type,
        "product": product,
        "order_type": order_type,
        "validity": validity,
        "price": 0,
        "trigger_price": 0,
        "disclosed_quantity": 0,
        "is_amo": False,
    }
    try:
        resp = httpx.post(
            f"{_sandbox_base_url()}/v2/order/place",
            headers={**headers, "Content-Type": "application/json"},
            json=body,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED on place_order — run upstox_login")
            return None
        if resp.status_code // 100 != 2:
            logger.warning(
                "[upstox_client] place_order non-2xx: %s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        return resp.json()
    except Exception as e:
        logger.warning("[upstox_client] place_order error: %s", e)
        return None
