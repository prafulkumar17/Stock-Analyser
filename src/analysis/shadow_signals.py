"""
Shadow-logging of filtered signals + hypothetical-outcome replay.

When a signal is filtered out (tier gate, regime gate) we record a ShadowSignal
with its would-be entry/stop/target. Later — once the trade's horizon has
elapsed — we replay daily candles to decide whether it WOULD have hit target
(win) or stop (loss) first. Aggregated, this tells you whether your filters are
saving you money or throwing away winners.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Callable, Optional

from sqlalchemy.orm import Session

from src.data.database import ShadowSignal


logger = logging.getLogger(__name__)

SHADOW_LOGGING_ENABLED = os.getenv("ENABLE_SHADOW_LOGGING", "1") == "1"


def record_shadow(
    db: Session, *, call_id: Optional[str], ticker: str, direction: str,
    skip_reason: str, price: float, stop: Optional[float],
    target: Optional[float], conflict_bucket: Optional[str] = None,
    conviction: Optional[float] = None, horizon_days: Optional[int] = None,
) -> Optional[ShadowSignal]:
    """Persist a filtered-out signal for later outcome replay. No-op if disabled."""
    if not SHADOW_LOGGING_ENABLED:
        return None
    s = ShadowSignal(
        call_id=call_id, ticker=ticker, direction=direction,
        skip_reason=skip_reason, conflict_bucket=conflict_bucket,
        conviction=conviction, price_at_signal=price, stop_loss=stop,
        target_price=target, horizon_days=horizon_days, status="pending",
        created_at=datetime.utcnow(),
    )
    db.add(s); db.commit()
    return s


def resolve_outcome(
    direction: str, entry: Optional[float], stop: Optional[float],
    target: Optional[float], candles: list,
) -> tuple[str, Optional[float]]:
    """
    Replay chronological daily candles (each a (high, low, close) tuple, starting
    the day after the signal) and decide the hypothetical outcome.

    Returns (status, hypothetical_return_pct). BUY wins if a day's high reaches
    target before any day's low reaches stop; SELL is the mirror. If both are
    touched the same day we assume the stop hit first (conservative). If neither
    is hit within the candles, it's 'expired' at the last close. No candles ->
    'unresolved'.
    """
    if entry is None or entry <= 0 or not candles:
        return ("unresolved", None)
    for high, low, _close in candles:
        if direction == "BUY":
            hit_stop = stop is not None and low <= stop
            hit_target = target is not None and high >= target
        else:  # SELL / short
            hit_stop = stop is not None and high >= stop
            hit_target = target is not None and low <= target
        if hit_stop:
            r = ((stop - entry) if direction == "BUY" else (entry - stop)) / entry * 100
            return ("loss", r)
        if hit_target:
            r = ((target - entry) if direction == "BUY" else (entry - target)) / entry * 100
            return ("win", r)
    last_close = candles[-1][2]
    r = ((last_close - entry) if direction == "BUY" else (entry - last_close)) / entry * 100
    return ("expired", r)


def _default_fetch_candles(ticker: str, start: datetime, end: datetime) -> list:
    """Daily (high, low, close) for `ticker` over (start, end]. Best-effort via yfinance."""
    try:
        import yfinance as yf

        data = yf.download(ticker, start=start.date().isoformat(),
                           end=(end + timedelta(days=1)).date().isoformat(),
                           progress=False)
        if data is None or data.empty:
            return []
        out = []
        for h, l, c in zip(data["High"].tolist(), data["Low"].tolist(),
                           data["Close"].tolist()):
            if h is not None and l is not None and c is not None:
                out.append((float(h), float(l), float(c)))
        return out
    except Exception as e:  # pragma: no cover - network/dep dependent
        logger.warning("[shadow] candle fetch failed for %s: %s", ticker, e)
        return []


def resolve_pending_shadows(
    db: Session,
    fetch_candles: Callable[[str, datetime, datetime], list] = _default_fetch_candles,
    now: Optional[datetime] = None,
) -> int:
    """Resolve shadow signals whose horizon has elapsed. Returns count resolved."""
    now = now or datetime.utcnow()
    pending = db.query(ShadowSignal).filter(ShadowSignal.status == "pending").all()
    resolved = 0
    for s in pending:
        horizon = s.horizon_days or 5
        window_end = s.created_at + timedelta(days=horizon)
        if now < window_end:
            continue  # not yet ripe
        candles = fetch_candles(s.ticker, s.created_at, window_end)
        status, ret = resolve_outcome(
            s.direction, s.price_at_signal, s.stop_loss, s.target_price, candles,
        )
        s.status = status
        s.hypothetical_return_pct = ret
        s.resolved_at = now
        resolved += 1
    if resolved:
        db.commit()
    return resolved


def shadow_summary(db: Session) -> Optional[dict]:
    """Aggregate resolved shadow signals: win-rate and avg hypothetical return,
    overall and by skip reason. None if nothing resolved yet."""
    resolved = (db.query(ShadowSignal)
                  .filter(ShadowSignal.status.in_(("win", "loss", "expired")))
                  .all())
    if not resolved:
        return None

    def _agg(rows):
        n = len(rows)
        wins = sum(1 for s in rows if s.status == "win")
        rets = [s.hypothetical_return_pct or 0.0 for s in rows]
        return {"n": n, "win_rate": wins / n * 100, "avg_return_pct": sum(rets) / n}

    by_reason = {}
    for reason in sorted({s.skip_reason for s in resolved}):
        by_reason[reason] = _agg([s for s in resolved if s.skip_reason == reason])

    out = _agg(resolved)
    out["by_reason"] = by_reason
    return out
