"""End-to-end: news_poll job should run the brain and tag emitted calls with sector."""
import json
from unittest.mock import patch

import pytest

from src.brain.schemas import Article
from src.data.database import BrainCall, ProcessedArticle
from src.scheduler.jobs import news_poll_job


SAMPLE_RIPPLE = json.dumps({
    "event": "TCS Q4 results beat estimates",
    "tier_1": [{"asset_hint": "TCS.NS", "direction": "BUY",
                "conviction": 0.85, "reasoning": "Earnings beat"}],
    "tier_2": [], "tier_3": []
})

SAMPLE_PER_ASSET = {
    "company": {}, "fundamental": {"score": 7.0},
    "technical": {"score": 7.5, "trend": "Bullish"},
    "trend": {}, "news": {},
    "recommendation": {"decision": "BUY", "final_score": 7.2},
}


@pytest.mark.integration
def test_news_poll_e2e_tags_tcs_call_with_it_sector(in_memory_db, patched_llm, monkeypatch):
    patched_llm.set_default(SAMPLE_RIPPLE)

    article = Article(
        article_id="e2e-tcs", source="rss-test",
        title="TCS Q4 results beat estimates",
        url="u", published_at="t", summary="",
    )
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [article])

    with patch("src.brain.per_asset_validator.run_analysis", return_value=SAMPLE_PER_ASSET):
        with patch("src.brain.universe._yfinance_volume_check",
                   return_value=(True, 5_00_00_000)):
            news_poll_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].ticker == "TCS.NS"
    assert calls[0].sector == "IT"
    assert calls[0].generated_by == "news_event"

    # Article was marked processed
    assert in_memory_db.query(ProcessedArticle).filter_by(article_id="e2e-tcs").one()
