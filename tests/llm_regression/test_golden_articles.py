"""
Regression tests using real Gemini against golden article fixtures.

Run with `--use-real-llm` flag to enable. Default is to skip (so local
runs and CI are not throttled by Gemini rate limits).

These tests use tolerance-based assertions: direction + tier + presence
of expected tickers, NOT exact wording.
"""
import json
from pathlib import Path

import pytest

from src.brain.ripple_expander import expand_ripples
from src.brain.schemas import Article


FIXTURES_DIR = Path(__file__).parent / "fixtures" / "articles"


def _load_fixtures():
    return [json.loads(p.read_text()) for p in sorted(FIXTURES_DIR.glob("*.json"))]


@pytest.mark.llm_regression
@pytest.mark.parametrize("fixture", _load_fixtures(), ids=lambda f: f["article"]["article_id"])
def test_golden_article_matches_expectations(fixture, request):
    if not request.config.getoption("--use-real-llm", default=False):
        pytest.skip("Real LLM regression suite — pass --use-real-llm to run")

    article = Article(**fixture["article"])
    graph = expand_ripples(article)

    expected = fixture["expected"]

    if "max_total_nodes" in expected:
        total = len(graph.tier_1) + len(graph.tier_2) + len(graph.tier_3)
        assert total <= expected["max_total_nodes"], (
            f"Expected ≤{expected['max_total_nodes']} nodes, got {total}: {graph}"
        )

    if "min_total_nodes" in expected:
        total = len(graph.tier_1) + len(graph.tier_2) + len(graph.tier_3)
        assert total >= expected["min_total_nodes"]

    if "tier_1_must_include_any" in expected:
        t1_assets = {n.asset_hint for n in graph.tier_1}
        expected_set = set(expected["tier_1_must_include_any"])
        assert t1_assets & expected_set, (
            f"Expected tier_1 to include any of {expected_set}, got {t1_assets}"
        )

    if "tier_2_must_include_any" in expected:
        t2_assets = {n.asset_hint for n in graph.tier_2}
        expected_set = set(expected["tier_2_must_include_any"])
        assert t2_assets & expected_set, (
            f"Expected tier_2 to include any of {expected_set}, got {t2_assets}"
        )

    if "directions_for_tier_1" in expected:
        t1_by_asset = {n.asset_hint: n.direction for n in graph.tier_1}
        for asset, expected_dir in expected["directions_for_tier_1"].items():
            if asset in t1_by_asset:
                assert t1_by_asset[asset] == expected_dir
