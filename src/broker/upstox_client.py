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
from datetime import date, datetime
from typing import Optional

import httpx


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
