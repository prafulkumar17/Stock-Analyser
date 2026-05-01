"""
Per-asset validator — wraps src.agents.orchestrator.run_analysis() with a 4h cache.

The wrapped pipeline gives fundamental + technical + trend + decision in ~4 LLM calls.
The cache keeps re-runs cheap when the same ticker recurs across many news items.
"""
import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from src.agents.orchestrator import run_analysis
from src.brain.schemas import PerAssetSnapshot
from src.data.database import PerAssetSnapshotCache


CACHE_TTL_HOURS = 4


def raw_to_snapshot(raw: dict) -> PerAssetSnapshot:
    """Map run_analysis() output → PerAssetSnapshot.

    Pass-through includes the existing decision_agent's pre-computed entry/stop/target
    levels, so the brain does not have to reinvent that logic.
    """
    fund = raw.get("fundamental", {}) or {}
    tech = raw.get("technical", {}) or {}
    rec = raw.get("recommendation", {}) or {}

    def _to_float(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    return PerAssetSnapshot(
        fundamental_score=float(fund.get("score") or 5.0),
        technical_score=float(tech.get("score") or 5.0),
        trend=str(tech.get("trend") or "Unknown"),
        rsi=tech.get("rsi"),
        macd_signal=tech.get("macd_signal"),
        decision=rec.get("decision"),
        final_score=rec.get("final_score"),
        recommended_entry=str(rec["entry_price"]) if rec.get("entry_price") else None,
        recommended_stop=_to_float(rec.get("stop_loss")),
        recommended_target=_to_float(rec.get("target_price")),
        current_price=_to_float(tech.get("current_price")),
    )


def get_snapshot(ticker: str, db: Session) -> PerAssetSnapshot:
    """
    Return a fresh-or-cached PerAssetSnapshot for the given ticker.
    Cache TTL is 4 hours.
    """
    cutoff = datetime.utcnow() - timedelta(hours=CACHE_TTL_HOURS)
    cached = (db.query(PerAssetSnapshotCache)
                .filter(PerAssetSnapshotCache.ticker == ticker,
                        PerAssetSnapshotCache.as_of >= cutoff)
                .first())
    if cached is not None:
        raw = json.loads(cached.snapshot_json)
        return raw_to_snapshot(raw)

    raw = run_analysis(ticker)
    # Upsert cache
    existing = db.query(PerAssetSnapshotCache).filter_by(ticker=ticker).first()
    if existing:
        existing.snapshot_json = json.dumps(raw, default=str)
        existing.as_of = datetime.utcnow()
    else:
        db.add(PerAssetSnapshotCache(
            ticker=ticker,
            snapshot_json=json.dumps(raw, default=str),
            as_of=datetime.utcnow(),
        ))
    db.commit()
    return raw_to_snapshot(raw)
