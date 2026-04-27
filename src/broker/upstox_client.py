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
