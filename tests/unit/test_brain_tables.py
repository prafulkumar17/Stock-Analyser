"""Verify brain tables are created and constraints enforced."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.data.database import (
    ProcessedArticle, ActiveThesis, BrainCall, BrainRunLog,
    LLMParseFailure, ValidationFailure, UniverseNomination,
    PerAssetSnapshotCache,
)


def test_processed_article_dedupe(in_memory_db):
    a = ProcessedArticle(article_id="abc", source="rss", fetched_at=datetime.utcnow())
    in_memory_db.add(a)
    in_memory_db.commit()

    dup = ProcessedArticle(article_id="abc", source="rss", fetched_at=datetime.utcnow())
    in_memory_db.add(dup)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_brain_call_unique_constraint(in_memory_db):
    base = dict(
        ticker="IGL.NS", direction="BUY", entry_price="475-480",
        entry_window="next 2 hours", stop_loss=462.0, target_price=510.0,
        time_horizon_days=5, reasoning="r",
        tier_depth=2, tier_conflict="Confirmed", conviction=0.7,
        ripple_chain_json='["e","T1","T2"]',
        source_news_json="[]",
        per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()),
        emit_market_state="open", data_freshness="fresh",
        article_id="news-1", hour_bucket=12345,
    )
    c1 = BrainCall(**base)
    in_memory_db.add(c1)
    in_memory_db.commit()

    c2 = BrainCall(**base)
    in_memory_db.add(c2)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_active_thesis_lifecycle(in_memory_db):
    t = ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    )
    in_memory_db.add(t)
    in_memory_db.commit()
    assert t.status == "open"
