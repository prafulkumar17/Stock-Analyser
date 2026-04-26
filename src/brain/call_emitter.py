"""
Call emitter — Pydantic-validated insert into brain_calls.

Idempotent: a UNIQUE(article_id, ticker, direction, hour_bucket) constraint
catches duplicate emits. On collision we return the existing call_id rather
than raising.
"""
import json
import time

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.brain.schemas import Call
from src.data.database import BrainCall


def _hour_bucket() -> int:
    return int(time.time() // 3600)


def emit_call(call: Call, article_id: str, db: Session) -> str:
    """
    Insert the call into brain_calls. Returns call_id.
    Idempotent — duplicate emits return the existing call_id.
    """
    hb = _hour_bucket()
    row = BrainCall(
        call_id=call.call_id.hex,
        article_id=article_id,
        ticker=call.ticker,
        direction=call.direction,
        entry_price=call.entry_price,
        entry_window=call.entry_window,
        stop_loss=call.stop_loss,
        target_price=call.target_price,
        time_horizon_days=call.time_horizon_days,
        reasoning=call.reasoning,
        tier_depth=call.tier_depth,
        tier_conflict=call.tier_conflict,
        conviction=call.conviction,
        ripple_chain_json=json.dumps(call.ripple_chain),
        source_news_json=json.dumps([s.model_dump() for s in call.source_news]),
        per_asset_snapshot_json=call.per_asset_snapshot.model_dump_json(),
        thesis_id=str(call.thesis_id),
        emit_market_state=call.emit_market_state,
        data_freshness=call.data_freshness,
        timestamp=call.timestamp,
        hour_bucket=hb,
    )
    try:
        db.add(row)
        db.commit()
        return row.call_id
    except IntegrityError:
        db.rollback()
        existing = (db.query(BrainCall)
                      .filter_by(article_id=article_id, ticker=call.ticker,
                                 direction=call.direction, hour_bucket=hb)
                      .first())
        return existing.call_id if existing else row.call_id
