"""Tests for the ripple expander."""
import json
import pytest
from pydantic import ValidationError

from src.brain.schemas import Article, RippleGraph
from src.brain.ripple_expander import expand_ripples, _parse_response


SAMPLE_LLM_RESPONSE = json.dumps({
    "event": "Iran strikes oil tankers in Strait of Hormuz",
    "tier_1": [
        {"asset_hint": "MCX_CRUDE", "direction": "BUY",
         "conviction": 0.85, "reasoning": "Supply disruption"},
        {"asset_hint": "MCX_GOLD", "direction": "BUY",
         "conviction": 0.70, "reasoning": "Safe haven"}
    ],
    "tier_2": [
        {"asset_hint": "IGL.NS", "direction": "BUY",
         "conviction": 0.65, "reasoning": "PNG substitute", "parent_idx": 0},
        {"asset_hint": "HPCL.NS", "direction": "SELL",
         "conviction": 0.70, "reasoning": "Oil importer hit", "parent_idx": 0}
    ],
    "tier_3": [
        {"asset_hint": "PETRONET.NS", "direction": "BUY",
         "conviction": 0.55, "reasoning": "LNG volumes", "parent_idx": 0}
    ]
})


def test_expand_ripples_returns_three_tier_graph(patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_LLM_RESPONSE)
    article = Article(
        article_id="x", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="u", published_at="t", summary="",
    )
    graph = expand_ripples(article)
    assert len(graph.tier_1) == 2
    assert len(graph.tier_2) == 2
    assert len(graph.tier_3) == 1


def test_expand_ripples_prunes_low_conviction(patched_llm):
    """Conviction below 0.5 must be dropped before going deeper."""
    response = json.dumps({
        "event": "minor news",
        "tier_1": [
            {"asset_hint": "X.NS", "direction": "BUY",
             "conviction": 0.3, "reasoning": "weak"}
        ],
        "tier_2": [
            {"asset_hint": "Y.NS", "direction": "BUY",
             "conviction": 0.9, "reasoning": "child of weak", "parent_idx": 0}
        ],
        "tier_3": []
    })
    patched_llm.script("minor news", response)
    article = Article(article_id="x", source="s", title="minor news",
                      url="u", published_at="t")
    graph = expand_ripples(article)
    # tier_1 node had conviction 0.3 → dropped → tier_2 child also dropped
    assert len(graph.tier_1) == 0
    assert len(graph.tier_2) == 0


def test_parse_response_handles_markdown_fenced_json():
    """LLMs often wrap JSON in ```json blocks. Parser must strip."""
    fenced = f"```json\n{SAMPLE_LLM_RESPONSE}\n```"
    graph = _parse_response(fenced)
    assert isinstance(graph, RippleGraph)
    assert len(graph.tier_1) == 2


def test_parse_response_raises_on_invalid_json():
    with pytest.raises(ValueError, match="parse"):
        _parse_response("not json at all")


def test_branching_caps_enforced_in_code(patched_llm):
    """If LLM returns 5 tier-1 nodes, only the top 3 by conviction are kept."""
    response = json.dumps({
        "event": "e",
        "tier_1": [
            {"asset_hint": f"X{i}.NS", "direction": "BUY",
             "conviction": 0.6 + i * 0.05, "reasoning": "x"}
            for i in range(5)
        ],
        "tier_2": [],
        "tier_3": []
    })
    patched_llm.script("e", response)
    article = Article(article_id="x", source="s", title="e", url="u", published_at="t")
    graph = expand_ripples(article)
    assert len(graph.tier_1) == 3
    convictions = [n.conviction for n in graph.tier_1]
    assert convictions == sorted(convictions, reverse=True)
