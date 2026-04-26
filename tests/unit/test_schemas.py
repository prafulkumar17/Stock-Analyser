"""Schema validation tests."""
import pytest
from pydantic import ValidationError

from src.brain.schemas import (
    Article, RippleNode, RippleGraph, Call, Direction,
    TierConflict, NewsSource, PerAssetSnapshot,
)


def test_article_minimal_ok():
    a = Article(
        article_id="abc123",
        source="rss-economictimes",
        title="Iran strikes oil tankers",
        url="https://example.com/x",
        published_at="2026-04-26T10:00:00Z",
        summary="Tankers hit in Strait of Hormuz",
    )
    assert a.title.startswith("Iran")


def test_ripple_node_conviction_range():
    with pytest.raises(ValidationError):
        RippleNode(
            asset_hint="IGL.NS", direction="BUY",
            conviction=1.5, reasoning="x", tier=1,
        )


def test_ripple_graph_branching_caps():
    """Branching caps are enforced in code (validator), not just docs."""
    nodes = [
        RippleNode(asset_hint=f"X{i}.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1)
        for i in range(5)
    ]
    with pytest.raises(ValidationError, match="tier_1.*max 3"):
        RippleGraph(event="e", tier_1=nodes, tier_2=[], tier_3=[])


def test_call_required_fields():
    snap = PerAssetSnapshot(
        fundamental_score=6.0, technical_score=6.5,
        trend="Bullish", rsi=55.0, macd_signal="Bullish crossover",
    )
    c = Call(
        ticker="IGL.NS", direction="BUY",
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="thesis",
        tier_depth=2, tier_conflict="Confirmed",
        conviction=0.72,
        ripple_chain=["event", "T1", "T2"],
        source_news=[NewsSource(title="t", url="u", source="s")],
        per_asset_snapshot=snap,
        thesis_id="00000000-0000-0000-0000-000000000001",
        emit_market_state="open", data_freshness="fresh",
    )
    assert c.tier_depth == 2
    assert c.direction == "BUY"


def test_call_invalid_tier_depth_rejected():
    with pytest.raises(ValidationError):
        Call(
            ticker="X", direction="BUY", entry_price="1", entry_window="now",
            stop_loss=0.9, target_price=1.1, time_horizon_days=1, reasoning="r",
            tier_depth=4,  # invalid
            tier_conflict="Confirmed", conviction=0.5,
            ripple_chain=["e"], source_news=[],
            per_asset_snapshot=PerAssetSnapshot(
                fundamental_score=5, technical_score=5, trend="x",
                rsi=50, macd_signal="x",
            ),
            thesis_id="00000000-0000-0000-0000-000000000001",
            emit_market_state="open", data_freshness="fresh",
        )
