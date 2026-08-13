"""
Daily indicator + news capture for open positions.

Phase-2 groundwork for a smarter exit. An indicator- or news-confirmed exit
cannot be backtested today because no per-position history exists:
position_analysis_results, stock_analyses and news_articles are all empty, and
scan_results holds one-off scans. This accumulates the missing series.

Called from mark_to_market rather than a scheduled job. The host machine is off
for much of market hours — thesis_reeval, pinned to 15:45 IST, has run 6 times
in the system's life. Riding the 5-minute job means capture happens whenever
anything happens at all.

Best-effort by construction: this is research instrumentation, and it must never
break position marking. Every failure degrades to a row with null indicators.
"""
import logging
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from src.analysis.technical_indicators import compute_technical_indicators
from src.data.database import PaperTrade, PositionSnapshot
from src.services.market_data_service import get_historical_prices


logger = logging.getLogger(__name__)

# OHLC per (ticker, day). Daily candles don't move intraday and mark_to_market
# runs every 5 minutes, so without this each ticker would be fetched ~75 times
# a session. Mirrors the per-day cache in src/options/atr.py.
_OHLC_CACHE: dict[tuple[str, date], Optional[dict]] = {}


def _indicators_for(ticker: str) -> Optional[dict]:
    """Indicator dict for `ticker`, or None if unavailable. Never raises."""
    key = (ticker, date.today())
    if key in _OHLC_CACHE:
        return _OHLC_CACHE[key]

    result: Optional[dict] = None
    try:
        df = get_historical_prices(ticker, period="6mo")
        if df is not None and not df.empty:
            computed = compute_technical_indicators(df)
            if "error" not in computed:
                result = computed
    except Exception as e:
        logger.warning("[snapshot] indicators unavailable for %s: %s", ticker, e)

    _OHLC_CACHE[key] = result
    return result


def capture_snapshot(db: Session, trade: PaperTrade) -> bool:
    """
    Record today's indicator and position state for one open trade.

    Returns True if a row was written, False if the trade is ineligible or a
    row already exists for today. Never raises.
    """
    if trade.asset_class == "option":
        return False

    today = date.today()
    # mark_to_market shares one session across every open trade in the loop
    # (jobs.py opens it once and reuses it). If a DB call here raises and is
    # left un-rolled-back, the session stays poisoned and every subsequent
    # trade's db.query(...) in the same run raises too — one bad snapshot
    # would cascade into the rest of the run. Guard every DB call for that
    # reason, not as defensive noise.
    try:
        existing = (db.query(PositionSnapshot)
                      .filter_by(trade_id=trade.trade_id, snapshot_date=today)
                      .first())
    except Exception as e:
        try:
            db.rollback()
        except Exception:
            # A failed rollback must not escape either: mark_to_market shares
            # one session across every trade, and options return early from
            # this function without touching the DB, so they will not heal a
            # poisoned session — only the next equity trade would.
            logger.exception("[snapshot] rollback failed for %s", trade.trade_id)
        logger.warning("[snapshot] could not check existing row for %s: %s",
                        trade.trade_id, e)
        return False
    if existing is not None:
        return False

    ind = _indicators_for(trade.ticker) or {}

    sma_50 = ind.get("sma_50")
    price = trade.current_price or trade.entry_price
    sma_dist = None
    if sma_50 and price:
        sma_dist = round(100.0 * (price - sma_50) / sma_50, 2)

    atr = ind.get("atr")
    atr_pct = round(100.0 * atr / price, 2) if atr and price else None

    days_open = None
    if trade.opened_at is not None:
        days_open = (datetime.utcnow() - trade.opened_at).days

    try:
        db.add(PositionSnapshot(
            trade_id=trade.trade_id,
            ticker=trade.ticker,
            snapshot_date=today,
            captured_at=datetime.utcnow(),
            rsi=ind.get("rsi"),
            macd_histogram=ind.get("macd_histogram"),
            sma_50_distance_pct=sma_dist,
            atr_pct=atr_pct,
            # NB: the indicator dict's key is "volume_trend", not "trend" —
            # using the wrong key here writes NULL forever and the gap is
            # invisible.
            volume_trend=ind.get("volume_trend"),
            news_count_24h=None,      # wired when the news series exists
            news_sentiment=None,
            unrealized_pnl_inr=trade.unrealized_pnl_inr,
            mfe_inr=trade.mfe_inr,
            mae_inr=trade.mae_inr,
            days_open=days_open,
        ))
        db.commit()
    except Exception as e:
        # Same reasoning as the existence-check guard above: a failed commit
        # left un-rolled-back poisons the shared session for every trade
        # evaluated after this one in the same mark_to_market run.
        try:
            db.rollback()
        except Exception:
            # A failed rollback must not escape either: see the guard above.
            logger.exception("[snapshot] rollback failed for %s", trade.trade_id)
        logger.warning("[snapshot] could not record %s: %s", trade.trade_id, e)
        return False
    return True
