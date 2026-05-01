"""
Per-asset validator — wraps src.agents.orchestrator.run_analysis() (equities)
or src.agents.commodity.orchestrator.run_commodity_analysis() (MCX symbols)
with a 4h cache.
"""
import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from src.agents.commodity.orchestrator import run_commodity_analysis
from src.agents.orchestrator import run_analysis
from src.brain.schemas import PerAssetSnapshot
from src.data.database import PerAssetSnapshotCache
from src.universe_data import load_mcx_universe


CACHE_TTL_HOURS = 4


def _is_mcx_ticker(ticker: str) -> bool:
    upper = ticker.upper()
    if upper.startswith("MCX_"):
        return True
    return upper in load_mcx_universe().keys()


def raw_to_snapshot(raw: dict) -> PerAssetSnapshot:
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


def _cache_key(ticker: str) -> str:
    upper = ticker.upper()
    if upper.startswith("MCX_"):
        return upper
    if upper in load_mcx_universe().keys():
        return f"MCX_{upper}"
    return ticker


def get_snapshot(ticker: str, db: Session) -> PerAssetSnapshot:
    cutoff = datetime.utcnow() - timedelta(hours=CACHE_TTL_HOURS)
    key = _cache_key(ticker)
    cached = (db.query(PerAssetSnapshotCache)
                .filter(PerAssetSnapshotCache.ticker == key,
                        PerAssetSnapshotCache.as_of >= cutoff)
                .first())
    if cached is not None:
        raw = json.loads(cached.snapshot_json)
        return raw_to_snapshot(raw)

    if _is_mcx_ticker(ticker):
        raw = run_commodity_analysis(ticker)
    else:
        raw = run_analysis(ticker)

    existing = db.query(PerAssetSnapshotCache).filter_by(ticker=key).first()
    if existing:
        existing.snapshot_json = json.dumps(raw, default=str)
        existing.as_of = datetime.utcnow()
    else:
        db.add(PerAssetSnapshotCache(
            ticker=key,
            snapshot_json=json.dumps(raw, default=str),
            as_of=datetime.utcnow(),
        ))
    db.commit()
    return raw_to_snapshot(raw)
