"""Tests for the memory module (cooldown + thesis lookup)."""
from datetime import datetime, timedelta
from uuid import uuid4

from src.brain.memory import (
    is_under_cooldown, find_open_thesis_opposite, open_thesis,
)
from src.data.database import ActiveThesis


def test_is_under_cooldown_true_within_24h(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=10),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is True


def test_is_under_cooldown_false_after_24h(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=30),  # > 24h ago
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is False


def test_is_under_cooldown_distinct_per_direction(in_memory_db):
    in_memory_db.add(ActiveThesis(
        thesis_id=str(uuid4()), asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=2),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    assert is_under_cooldown("IGL.NS", "BUY", db=in_memory_db) is True
    assert is_under_cooldown("IGL.NS", "SELL", db=in_memory_db) is False


def test_find_open_thesis_opposite(in_memory_db):
    tid = str(uuid4())
    in_memory_db.add(ActiveThesis(
        thesis_id=tid, asset="IGL.NS", direction="BUY",
        opened_at=datetime.utcnow() - timedelta(hours=4),
        expires_at=datetime.utcnow() + timedelta(days=5),
        conviction=0.7, source_news_ids_json="[]", status="open",
    ))
    in_memory_db.commit()
    found = find_open_thesis_opposite("IGL.NS", "SELL", db=in_memory_db)
    assert found is not None
    assert found.thesis_id == tid


def test_open_thesis_creates_row(in_memory_db):
    tid = open_thesis(
        asset="MCX_GOLD", direction="BUY",
        time_horizon_days=5, conviction=0.8,
        source_news_ids=["news-1"], db=in_memory_db,
    )
    row = in_memory_db.query(ActiveThesis).filter_by(thesis_id=tid).one()
    assert row.asset == "MCX_GOLD"
    assert row.status == "open"
