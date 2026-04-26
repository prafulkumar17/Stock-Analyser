"""Tests for per_asset_validator (wrapper around run_analysis with cache)."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch

from src.brain.per_asset_validator import get_snapshot
from src.brain.schemas import PerAssetSnapshot
from src.data.database import PerAssetSnapshotCache


SAMPLE_RAW = {
    "company": {"name": "IGL", "sector": "Energy"},
    "fundamental": {"score": 6.8, "summary": "ok"},
    "technical": {"score": 7.1, "trend": "Bullish", "rsi": 58.0,
                  "macd_signal": "Bullish crossover"},
    "trend": {"trend_direction": "Uptrend"},
    "news": {"sentiment": "Neutral"},
    "recommendation": {"decision": "BUY", "final_score": 7.0},
}


def test_get_snapshot_calls_run_analysis_on_cache_miss(in_memory_db):
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_RAW) as mock:
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    mock.assert_called_once_with("IGL.NS")
    assert isinstance(snap, PerAssetSnapshot)
    assert snap.fundamental_score == 6.8
    assert snap.decision == "BUY"


def test_get_snapshot_uses_cache_within_4h(in_memory_db):
    in_memory_db.add(PerAssetSnapshotCache(
        ticker="IGL.NS",
        snapshot_json=json.dumps(SAMPLE_RAW),
        as_of=datetime.utcnow() - timedelta(hours=2),
    ))
    in_memory_db.commit()

    with patch("src.brain.per_asset_validator.run_analysis",
               side_effect=AssertionError("should be cached")):
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    assert snap.fundamental_score == 6.8


def test_get_snapshot_refetches_when_cache_stale(in_memory_db):
    in_memory_db.add(PerAssetSnapshotCache(
        ticker="IGL.NS",
        snapshot_json=json.dumps({"old": "data"}),
        as_of=datetime.utcnow() - timedelta(hours=5),  # > 4h TTL
    ))
    in_memory_db.commit()

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_RAW):
        snap = get_snapshot("IGL.NS", db=in_memory_db)
    assert snap.decision == "BUY"
