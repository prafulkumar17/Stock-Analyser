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


def _broker_tx_type(direction: str) -> str:
    """
    Map internal PaperTrade.direction to a Upstox-acceptable transaction_type.

    The brain emits "REVERSE" to mean "flip the prior thesis"; ledger._pnl_inr
    already treats REVERSE the same as SELL (entry-exit profit formula). The
    Upstox order API only accepts BUY or SELL — sending "REVERSE" returns
    UDAPI1057 ("invalid transaction_type"). Map REVERSE -> SELL here so the
    mirror is consistent with the internal P&L semantics.
    """
    d = (direction or "").upper()
    return "SELL" if d == "REVERSE" else d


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
            "transaction_type": _broker_tx_type(trade.direction),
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
            "transaction_type": _broker_tx_type(trade.direction),
        }
    return None  # mf, or anything else, is not mirrored


def _build_close_params(trade: PaperTrade) -> Optional[dict]:
    """Same as open, but flip the transaction_type."""
    base = _build_open_params(trade)
    if base is None:
        return None
    return {**base, "transaction_type": _flip(base["transaction_type"])}


def _record(
    db: Session, *, trade: PaperTrade, action: str, params: dict,
    status: str, upstox_order_id: Optional[str] = None,
    error_msg: Optional[str] = None,
) -> None:
    try:
        db.add(SandboxOrder(
            trade_id=trade.trade_id,
            action=action,
            instrument_key=params["instrument_key"],
            quantity=params["quantity"],
            transaction_type=params["transaction_type"],
            status=status,
            upstox_order_id=upstox_order_id,
            error_msg=error_msg,
        ))
        db.commit()
    except Exception as e:
        logger.exception("[paper_broker] failed to record SandboxOrder: %s", e)


def _mirror(action: str, trade: PaperTrade, params: dict) -> None:
    """Common path: call upstox, write SandboxOrder, swallow all errors."""
    db = None
    try:
        db = SessionLocal()
        try:
            resp = upstox_client.place_order(
                instrument_key=params["instrument_key"],
                quantity=params["quantity"],
                transaction_type=params["transaction_type"],
            )
        except Exception as e:
            logger.warning(
                "[paper_broker] %s mirror raised for trade %s: %s",
                action, trade.trade_id, e,
            )
            _record(db, trade=trade, action=action, params=params,
                    status="error", error_msg=str(e))
            return

        if resp is None:
            _record(db, trade=trade, action=action, params=params,
                    status="error",
                    error_msg="place_order returned None (auth/network/4xx)")
            return

        order_id = (resp.get("data") or {}).get("order_id")
        _record(db, trade=trade, action=action, params=params,
                status="sent", upstox_order_id=order_id)
    except Exception as e:
        logger.exception(
            "[paper_broker] %s mirror unexpected failure for trade %s: %s",
            action, trade.trade_id, e,
        )
    finally:
        if db is not None:
            db.close()


def mirror_open(trade: PaperTrade) -> None:
    """
    Best-effort: place an open order in Upstox sandbox for this trade.
    Never raises. Silent no-op when mirror is disabled or asset class is
    not mirrorable (mf, bare MCX commodity ticker).
    """
    if not _should_mirror():
        return
    try:
        params = _build_open_params(trade)
    except Exception as e:
        logger.exception("[paper_broker] open params build failed: %s", e)
        return
    if params is None:
        return
    _mirror("open", trade, params)


def mirror_close(trade: PaperTrade, exit_reason: str) -> None:
    """
    Best-effort: place a close order in Upstox sandbox for this trade.
    Same shape as mirror_open but transaction_type is flipped.
    `exit_reason` is logged but not stored on the order row (column-light by design).
    """
    if not _should_mirror():
        return
    try:
        params = _build_close_params(trade)
    except Exception as e:
        logger.exception("[paper_broker] close params build failed: %s", e)
        return
    if params is None:
        return
    logger.info(
        "[paper_broker] mirror_close trade=%s reason=%s",
        trade.trade_id, exit_reason,
    )
    _mirror("close", trade, params)
