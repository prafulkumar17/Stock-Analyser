"""End-to-end test for the REVERSE-trigger flow."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import ActiveThesis, BrainCall


@pytest.mark.integration
def test_reverse_flow(in_memory_db, patched_llm):
    # Open existing BUY thesis on MCX_CRUDE
    original_tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=original_tid, asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json='["earlier"]', status="open",
    ))
    in_memory_db.commit()

    # Script ripple: a SELL signal on MCX_CRUDE with high conviction
    ripple_response = json.dumps({
        "event": "Iran de-escalates, oil supply restored",
        "tier_1": [{"asset_hint": "MCX_CRUDE", "direction": "SELL",
                    "conviction": 0.8, "reasoning": "Supply normalized"}],
        "tier_2": [], "tier_3": []
    })
    # Key on a string unique to the ripple-expander system prompt, not the article title
    # (the reverse-trigger prompt also contains the article title, so we must use
    # a substring that only appears in the ripple call's human message)
    patched_llm.script("Produce the ripple graph", ripple_response)
    # The reverse_trigger LLM call (which does NOT contain "Produce the ripple graph")
    # falls through to the default → FakeLLM returns "YES"
    patched_llm.set_default("YES")

    article = Article(
        article_id="reverse-001", source="rss",
        title="Iran de-escalates, oil supply restored",
        url="u", published_at="t",
    )

    sample_snap = {
        "company": {}, "fundamental": {"score": 4.0}, "technical": {"score": 3.5, "trend": "Bearish"},
        "trend": {}, "news": {}, "recommendation": {"decision": "SELL", "final_score": 3.5},
    }
    with patch("src.brain.per_asset_validator.run_analysis", return_value=sample_snap):
        run_brain_for_article(article, db=in_memory_db)

    # Original thesis should be closed
    original = in_memory_db.query(ActiveThesis).filter_by(thesis_id=original_tid).one()
    assert original.status == "reversed"

    # A REVERSE call should have been emitted
    reverse_calls = in_memory_db.query(BrainCall).filter_by(direction="REVERSE").all()
    assert len(reverse_calls) == 1
    assert reverse_calls[0].ticker == "MCX_CRUDE"
