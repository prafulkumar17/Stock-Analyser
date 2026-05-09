"""
Best-effort mirror of paper trades to Upstox sandbox.

Public surface:
  - mirror_open(trade)          — call after committing a new PaperTrade
  - mirror_close(trade, reason) — call after closing a PaperTrade

Both functions read BROKER_MIRROR_ENABLED, place a market order against the
Upstox endpoint configured by UPSTOX_BASE_URL, and record the outcome in the
sandbox_orders table. They never raise — failures stay inside.

The local PaperTrade row is the source of truth; this module never modifies
the trade itself.
"""
import logging
import os
from typing import Optional

from sqlalchemy.orm import Session

from src.broker import upstox_client
from src.broker.instruments import equity_instrument_key
from src.data.database import PaperTrade, SandboxOrder, SessionLocal
from src.options.chain_fetcher import option_instrument_key


logger = logging.getLogger(__name__)


def _should_mirror() -> bool:
    return os.getenv("BROKER_MIRROR_ENABLED", "0") == "1"


def _flip(direction: str) -> str:
    return "SELL" if direction.upper() == "BUY" else "BUY"


def _is_mirrorable_equity(trade: PaperTrade) -> bool:
    """asset_class='equity' and the ticker is a real exchange ticker, not MCX_*."""
    if trade.asset_class != "equity":
        return False
    if (trade.ticker or "").startswith("MCX_"):
        return False
    return True


def _build_open_params(trade: PaperTrade) -> Optional[dict]:
    """Translate a freshly-opened PaperTrade into Upstox order params, or None."""
    if _is_mirrorable_equity(trade):
        ikey = equity_instrument_key(trade.ticker)
        if ikey is None:
            return None
        return {
            "instrument_key": ikey,
            "quantity": int(trade.quantity or 0),
            "transaction_type": (trade.direction or "").upper(),
        }
    if trade.asset_class == "option":
        ikey = option_instrument_key(
            trade.option_underlying, trade.option_strike,
            trade.option_expiry, trade.option_type,
        )
        if ikey is None:
            return None
        qty = int((trade.option_lots or 0) * (trade.option_lot_size or 0))
        if qty <= 0:
            return None
        return {
            "instrument_key": ikey,
            "quantity": qty,
            "transaction_type": (trade.direction or "").upper(),
        }
    return None  # mf, or anything else, is not mirrored


def _build_close_params(trade: PaperTrade) -> Optional[dict]:
    """Same as open, but flip the transaction_type."""
    base = _build_open_params(trade)
    if base is None:
        return None
    return {**base, "transaction_type": _flip(base["transaction_type"])}
