"""
Cost regression: verify that processing a representative day's articles
stays under the LLM call budget for free Gemini Flash (1500 RPD).

We mock the LLM and count calls. Threshold = 1200 (200 headroom).
"""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article


# A realistic day's news mix: 30 articles, varied
def _generate_articles(count=30):
    return [
        Article(article_id=f"day-{i}", source="rss-test",
                title=f"Article {i} about markets and oil",
                url=f"https://example.com/{i}", published_at="t")
        for i in range(count)
    ]


SIMPLE_RIPPLE = json.dumps({
    "event": "x",
    "tier_1": [{"asset_hint": "RELIANCE.NS", "direction": "BUY",
                "conviction": 0.7, "reasoning": "x"}],
    "tier_2": [{"asset_hint": "TCS.NS", "direction": "BUY",
                "conviction": 0.7, "reasoning": "x", "parent_idx": 0}],
    "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {}, "fundamental": {"score": 6.0},
    "technical": {"score": 6.5, "trend": "Bullish"},
    "trend": {}, "news": {}, "recommendation": {"decision": "BUY", "final_score": 6.2},
}


@pytest.mark.cost
def test_30_articles_stay_under_budget(in_memory_db, patched_llm):
    patched_llm.set_default(SIMPLE_RIPPLE)

    articles = _generate_articles(30)
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            for article in articles:
                run_brain_for_article(article, db=in_memory_db)

    # patched_llm.calls only counts ripple + reverse_trigger LLM calls.
    # Per-asset LLM calls are mocked above (run_analysis is the wrapper).
    actual_llm_calls = len(patched_llm.calls)
    assert actual_llm_calls <= 1200, (
        f"Cost regression: {actual_llm_calls} brain LLM calls for 30 articles "
        f"exceeds budget of 1200"
    )
    print(f"\n[cost] 30 articles -> {actual_llm_calls} brain LLM calls")
