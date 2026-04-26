"""Tests for the reverse trigger logic."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

from src.brain.reverse_trigger import check_for_reverse
from src.brain.schemas import RippleNode, Article
from src.data.database import ActiveThesis


def _node(direction, conviction=0.8):
    return RippleNode(
        asset_hint="MCX_CRUDE", direction=direction,
        conviction=conviction, reasoning="r", tier=1,
    )


def _article(title="Iran de-escalates"):
    return Article(article_id="a1", source="rss", title=title,
                   url="u", published_at="t", summary="")


def test_reverse_fires_when_llm_says_contradicts(patched_llm, in_memory_db):
    # Open a BUY thesis on MCX_CRUDE
    tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=tid, asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json='["earlier-news"]', status="open",
    ))
    in_memory_db.commit()

    # New SELL signal with conviction >= 0.6 — opposite to open thesis
    patched_llm.set_default("YES")
    new_node = _node("SELL", conviction=0.75)
    article = _article()

    result = check_for_reverse(new_node, article, db=in_memory_db)
    assert result is not None
    assert result["original_thesis_id"] == tid
    assert result["should_reverse"] is True


def test_reverse_skips_when_no_opposite_thesis(patched_llm, in_memory_db):
    new_node = _node("SELL", conviction=0.8)
    article = _article()
    result = check_for_reverse(new_node, article, db=in_memory_db)
    assert result is None  # nothing to reverse against


def test_reverse_skips_low_conviction(patched_llm, in_memory_db):
    """Tier-1 conviction < 0.6 should not trigger a reverse check."""
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    new_node = _node("SELL", conviction=0.55)
    result = check_for_reverse(new_node, _article(), db=in_memory_db)
    assert result is None


def test_reverse_skips_when_llm_says_no(patched_llm, in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="MCX_CRUDE", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.85, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    patched_llm.set_default("NO")
    new_node = _node("SELL", conviction=0.8)
    result = check_for_reverse(new_node, _article(), db=in_memory_db)
    assert result is not None
    assert result["should_reverse"] is False
