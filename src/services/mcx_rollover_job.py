"""
Monthly job: refresh MCX instrument tokens in src/universe_data/mcx_universe.json.

Fetches the Upstox MCX instruments dump (gzipped JSON), picks the nearest
future expiry per known symbol, rotates instrument_key_active /
instrument_key_previous, and atomically writes the file (temp + os.replace).

On any fetch / parse failure: keeps the last-known-good config and logs.
On success: returns a dict of {symbol: {old_active, new_active, expiry}}.
"""
import gzip
import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import httpx

from src.universe_data import load_mcx_universe


logger = logging.getLogger(__name__)


UNIVERSE_FILE = Path(__file__).resolve().parents[1] / "universe_data" / "mcx_universe.json"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz"


def _fetch_instruments() -> Optional[list[dict]]:
    try:
        resp = httpx.get(INSTRUMENTS_URL, timeout=30.0)
        if resp.status_code != 200:
            logger.warning("[mcx_rollover] instruments fetch failed: status=%s",
                           resp.status_code)
            return None
        raw = gzip.decompress(resp.content)
        data = json.loads(raw)
        return data if isinstance(data, list) else None
    except Exception as e:
        logger.warning("[mcx_rollover] instruments fetch failed: %s", e)
        return None


def _parse_expiry(row: dict) -> Optional[date]:
    raw = row.get("expiry")
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.utcfromtimestamp(raw / 1000.0).date()
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return datetime.strptime(str(raw), "%Y-%m-%d").date()
    except ValueError:
        return None


def _is_future_for_symbol(row: dict, symbol: str) -> bool:
    sym = (row.get("asset_symbol") or row.get("name") or "").upper()
    seg = (row.get("segment") or "").upper()
    instr = (row.get("instrument_type") or "").upper()
    return sym == symbol.upper() and seg == "MCX_FO" and "FUT" in instr


def _pick_nth(instruments: list[dict], symbol: str, today: date, n: int = 1) -> Optional[dict]:
    candidates = []
    for row in instruments:
        if not _is_future_for_symbol(row, symbol):
            continue
        exp = _parse_expiry(row)
        if exp is None or exp <= today:
            continue
        candidates.append((exp, row))
    if len(candidates) < n:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[n - 1][1]


def run_rollover(today: Optional[date] = None, dry_run: bool = False) -> dict:
    """Refresh active/previous instrument keys for every symbol in the universe."""
    today = today or date.today()
    instruments = _fetch_instruments()
    if instruments is None:
        return {}

    universe = json.loads(UNIVERSE_FILE.read_text())

    diff: dict = {}
    for symbol, cfg in universe.items():
        new_row = _pick_nth(instruments, symbol, today, 1)
        if new_row is None:
            logger.warning("[mcx_rollover] %s: no future expiry found", symbol)
            continue
        new_key = new_row.get("instrument_key")
        if not new_key:
            continue
        old_active = cfg.get("instrument_key_active") or ""
        if new_key == old_active:
            continue

        is_placeholder = "PLACEHOLDER" in old_active or not old_active.startswith("MCX_FO|")
        if is_placeholder:
            prev_row = _pick_nth(instruments, symbol, today, 2)
            new_prev_key = (prev_row.get("instrument_key") if prev_row else None) or old_active
        else:
            new_prev_key = old_active

        diff[symbol] = {
            "old_active": old_active,
            "new_active": new_key,
            "expiry": str(_parse_expiry(new_row)),
        }
        cfg["instrument_key_previous"] = new_prev_key
        cfg["instrument_key_active"] = new_key

    if dry_run:
        for symbol, info in diff.items():
            print(f"[MCX:{symbol}] DRY-RUN {info['old_active']} -> {info['new_active']} ({info['expiry']})")
        return diff

    if diff:
        tmp = str(UNIVERSE_FILE) + ".tmp"
        Path(tmp).write_text(json.dumps(universe, indent=2))
        os.replace(tmp, UNIVERSE_FILE)
        load_mcx_universe.cache_clear()

    return diff


def mcx_universe_refresh_job():
    """Scheduled-job wrapper: runs run_rollover and emails on diff."""
    diff = run_rollover()
    if not diff:
        logger.info("[mcx_rollover] no changes")
        return
    try:
        from src.notifier.email_sender import send_html_email
        body_lines = [
            f"<li>{sym}: {info['old_active']} -> {info['new_active']} ({info['expiry']})</li>"
            for sym, info in diff.items()
        ]
        send_html_email(
            subject=f"[MCX rollover] {len(diff)} symbol(s) refreshed",
            html_body=f"<ul>{''.join(body_lines)}</ul>",
            text_body="\n".join(
                f"{sym}: {info['old_active']} -> {info['new_active']} ({info['expiry']})"
                for sym, info in diff.items()
            ),
        )
    except Exception as e:
        logger.warning("[mcx_rollover] email failed: %s", e)
