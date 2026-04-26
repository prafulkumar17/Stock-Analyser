"""Verify article is NOT marked processed if anything fails mid-pipeline."""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import ProcessedArticle


@pytest.mark.integration
def test_article_marked_processed_even_on_per_asset_failure(in_memory_db, patched_llm):
    """If per_asset_validator raises, the orchestrator catches it, skips that
    candidate, and still marks the article processed (avoid infinite retry)."""
    ripple_response = json.dumps({
        "event": "x",
        "tier_1": [{"asset_hint": "MCX_CRUDE", "direction": "BUY",
                    "conviction": 0.7, "reasoning": "x"}],
        "tier_2": [], "tier_3": []
    })
    patched_llm.script("x", ripple_response)
    article = Article(article_id="atomic-001", source="rss",
                      title="x", url="u", published_at="t")

    # per_asset_validator fails
    with patch("src.brain.per_asset_validator.run_analysis",
               side_effect=RuntimeError("yfinance down")):
        run_brain_for_article(article, db=in_memory_db)

    # Article IS marked processed (we don't want infinite retries on a broken candidate)
    # but no calls should have been emitted
    from src.data.database import BrainCall
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="atomic-001").one()
    assert in_memory_db.query(BrainCall).count() == 0


@pytest.mark.integration
def test_article_not_processed_when_ripple_expansion_fails(in_memory_db, patched_llm):
    """If ripple expansion itself fails, article should NOT be marked processed
    (so we can retry next scan)."""
    # No script set → FakeLLM raises AssertionError
    article = Article(article_id="atomic-002", source="rss",
                      title="unscripted", url="u", published_at="t")
    run_brain_for_article(article, db=in_memory_db)
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="atomic-002").first() is None
