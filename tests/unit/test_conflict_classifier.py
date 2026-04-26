"""Table-driven tests for the conflict classifier."""
import pytest

from src.brain.conflict_classifier import classify
from src.brain.schemas import RippleNode, PerAssetSnapshot


def _node(direction):
    return RippleNode(
        asset_hint="X.NS", direction=direction,
        conviction=0.7, reasoning="x", tier=1,
    )


def _snap(decision=None, score=None):
    return PerAssetSnapshot(
        fundamental_score=score or 5.0,
        technical_score=score or 5.0,
        trend="x", rsi=50.0, macd_signal="x",
        decision=decision, final_score=score,
    )


@pytest.mark.parametrize("news_dir, decision, final_score, expected", [
    # BUY thesis
    ("BUY", "BUY", 7.0, "Confirmed"),
    ("BUY", "HOLD", 5.0, "News-only"),
    ("BUY", "SELL", 3.0, "Conflicted"),
    ("BUY", None, 7.5, "Confirmed"),    # no decision string but high score
    ("BUY", None, 5.0, "News-only"),    # neutral score
    ("BUY", None, 3.0, "Conflicted"),
    # SELL thesis
    ("SELL", "SELL", 3.0, "Confirmed"),
    ("SELL", "HOLD", 5.0, "News-only"),
    ("SELL", "BUY", 7.0, "Conflicted"),
    ("SELL", None, 3.0, "Confirmed"),
    ("SELL", None, 5.0, "News-only"),
    ("SELL", None, 7.0, "Conflicted"),
])
def test_classify_table(news_dir, decision, final_score, expected):
    result = classify(_node(news_dir), _snap(decision=decision, score=final_score))
    assert result == expected


def test_classify_handles_missing_snapshot_data():
    """If snapshot has neither decision nor score, treat as News-only (neutral)."""
    snap = PerAssetSnapshot(
        fundamental_score=5, technical_score=5,
        trend="x", rsi=50, macd_signal="x",
        decision=None, final_score=None,
    )
    assert classify(_node("BUY"), snap) == "News-only"
