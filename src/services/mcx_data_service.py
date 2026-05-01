"""
MCX continuous-contract data service.

Stitches the active near-month future with the tail of the previous contract
to produce a continuous price series across monthly rollovers. Back-adjusts
the OHLC of the previous contract by a multiplicative factor computed at the
seam (active_open_at_seam / prev_close_at_seam) so that RSI/MACD/SMA do not
see a fake gap on rollover day.

Volume is NOT back-adjusted — only OHLC.
"""
import logging

import pandas as pd

from src.broker.upstox_client import get_historical_candles


logger = logging.getLogger(__name__)


def get_continuous_mcx_history(
    symbol: str,
    universe_cfg: dict,
    days: int = 90,
) -> pd.DataFrame:
    """
    Build a continuous daily OHLCV+OI history for an MCX commodity.

    Args:
        symbol: Display symbol (e.g., 'GOLD'); used only for logging.
        universe_cfg: dict with at least 'instrument_key_active' and
            optionally 'instrument_key_previous'.
        days: Number of bars to return (most recent).

    Returns:
        DataFrame indexed by tz-aware Asia/Kolkata datetime, columns
        [open, high, low, close, volume, oi]. Empty DataFrame on failure.
    """
    active_key = universe_cfg.get("instrument_key_active")
    prev_key = universe_cfg.get("instrument_key_previous")

    if not active_key:
        logger.warning("[mcx_data_service] %s: no instrument_key_active", symbol)
        return pd.DataFrame()

    active = get_historical_candles(active_key)
    if not active.empty and len(active) >= days:
        return active.tail(days)

    if not prev_key:
        if active.empty:
            logger.warning(
                "[mcx_data_service] %s: empty active, no prev configured", symbol)
        return active.tail(days) if not active.empty else pd.DataFrame()

    prev = get_historical_candles(prev_key)
    if prev.empty and active.empty:
        logger.warning(
            "[mcx_data_service] %s: both active and previous empty", symbol)
        return pd.DataFrame()
    if prev.empty:
        return active.tail(days)
    if active.empty:
        return prev.tail(days)

    prev_last_close = float(prev["close"].iloc[-1])
    active_first_open = float(active["open"].iloc[0])
    if prev_last_close <= 0:
        logger.warning(
            "[mcx_data_service] %s: prev_last_close <= 0, skipping stitch", symbol)
        return active.tail(days)
    factor = active_first_open / prev_last_close

    prev_adj = prev.copy()
    for col in ("open", "high", "low", "close"):
        prev_adj[col] = prev_adj[col] * factor

    combined = pd.concat([prev_adj, active]).sort_index()
    combined = combined[~combined.index.duplicated(keep="last")]
    return combined.tail(days)
