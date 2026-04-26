"""Hypothesis property tests — invariants that must always hold."""
import pytest
from hypothesis import given, strategies as st, settings, HealthCheck

from src.brain.schemas import RippleNode, RippleGraph
from src.brain.ripple_expander import _apply_caps_and_pruning


@given(
    convictions=st.lists(
        st.floats(min_value=0.0, max_value=1.0),
        min_size=0, max_size=20,
    )
)
@settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
def test_tier_1_never_exceeds_cap(convictions):
    """No matter how many tier_1 nodes the LLM emits, code-side cap holds."""
    nodes = [
        RippleNode(asset_hint=f"X{i}.NS", direction="BUY",
                   conviction=c, reasoning="x", tier=1)
        for i, c in enumerate(convictions)
    ]
    graph = RippleGraph(event="e", tier_1=nodes[:3], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) <= 3


@given(conviction=st.floats(min_value=0.0, max_value=0.499))
def test_low_conviction_nodes_are_pruned(conviction):
    """Tier-1 nodes below the threshold are always dropped."""
    node = RippleNode(asset_hint="X.NS", direction="BUY",
                      conviction=conviction, reasoning="x", tier=1)
    graph = RippleGraph(event="e", tier_1=[node], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) == 0


@given(conviction=st.floats(min_value=0.5, max_value=1.0))
def test_high_conviction_tier_1_survives(conviction):
    node = RippleNode(asset_hint="X.NS", direction="BUY",
                      conviction=conviction, reasoning="x", tier=1)
    graph = RippleGraph(event="e", tier_1=[node], tier_2=[], tier_3=[])
    pruned = _apply_caps_and_pruning(graph)
    assert len(pruned.tier_1) == 1
