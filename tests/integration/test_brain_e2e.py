"""End-to-end integration test for the brain orchestrator."""
import json
from unittest.mock import patch

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import BrainCall, ProcessedArticle


SAMPLE_RIPPLE = json.dumps({
    "event": "Iran strikes oil tankers in Strait of Hormuz",
    "tier_1": [
        {"asset_hint": "MCX_CRUDE", "direction": "BUY",
         "conviction": 0.85, "reasoning": "Supply disruption"}
    ],
    "tier_2": [
        {"asset_hint": "IGL.NS", "direction": "BUY",
         "conviction": 0.65, "reasoning": "PNG substitute", "parent_idx": 0}
    ],
    "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {"name": "x"},
    "fundamental": {"score": 6.5},
    "technical": {"score": 7.0, "trend": "Bullish",
                  "rsi": 55, "macd_signal": "Bullish crossover"},
    "trend": {}, "news": {},
    "recommendation": {"decision": "BUY", "final_score": 6.8},
}


@pytest.mark.integration
def test_brain_e2e_emits_calls_for_hormuz(in_memory_db, patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_RIPPLE)
    article = Article(
        article_id="hormuz-001", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="https://example.com/x", published_at="2026-04-26T10:00:00Z",
        summary="Tankers attacked overnight.",
    )

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            run_brain_for_article(article, db=in_memory_db)

    calls = in_memory_db.query(BrainCall).all()
    tickers = {c.ticker for c in calls}
    assert "MCX_CRUDE" in tickers
    assert "IGL.NS" in tickers
    assert all(c.tier_conflict == "Confirmed" for c in calls)

    # Article was marked processed
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="hormuz-001").one()


@pytest.mark.integration
def test_brain_e2e_idempotent_on_repeat(in_memory_db, patched_llm):
    patched_llm.script("Iran strikes oil tankers", SAMPLE_RIPPLE)
    article = Article(
        article_id="hormuz-002", source="rss-test",
        title="Iran strikes oil tankers in Strait of Hormuz",
        url="u", published_at="t",
    )
    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check", return_value=(True, 5_00_00_000)):
            run_brain_for_article(article, db=in_memory_db)
            # Second run on the same article should be a no-op
            run_brain_for_article(article, db=in_memory_db)

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 2  # MCX_CRUDE + IGL.NS, each emitted exactly once
