"""Tests for the call emitter."""
import json
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from src.brain.call_emitter import emit_call
from src.brain.schemas import Call, NewsSource, PerAssetSnapshot
from src.data.database import BrainCall


def _sample_call(article_id="news-1", ticker="IGL.NS", direction="BUY"):
    return Call(
        ticker=ticker, direction=direction,
        entry_price="475-480", entry_window="next 2 hours",
        stop_loss=462.0, target_price=510.0, time_horizon_days=5,
        reasoning="thesis",
        tier_depth=2, tier_conflict="Confirmed", conviction=0.72,
        ripple_chain=["event", "T1", "T2"],
        source_news=[NewsSource(title="t", url="u", source="s")],
        per_asset_snapshot=PerAssetSnapshot(
            fundamental_score=6.0, technical_score=6.5,
            trend="Bullish", rsi=55.0, macd_signal="Bullish crossover",
        ),
        thesis_id="00000000-0000-0000-0000-000000000001",
        emit_market_state="open", data_freshness="fresh",
    )


def test_emit_call_inserts_row(in_memory_db):
    cid = emit_call(_sample_call(), article_id="news-1", db=in_memory_db)
    assert isinstance(cid, str)
    row = in_memory_db.query(BrainCall).filter_by(call_id=cid).one()
    assert row.ticker == "IGL.NS"
    assert row.direction == "BUY"
    assert json.loads(row.ripple_chain_json) == ["event", "T1", "T2"]


def test_emit_call_idempotent_on_repeat(in_memory_db):
    """Re-emitting the same (article, ticker, direction, hour) is a no-op."""
    call = _sample_call()
    cid1 = emit_call(call, article_id="news-1", db=in_memory_db)
    # Second attempt should not raise but should return the existing call_id
    cid2 = emit_call(call, article_id="news-1", db=in_memory_db)
    assert cid2 == cid1
    rows = in_memory_db.query(BrainCall).filter_by(article_id="news-1").all()
    assert len(rows) == 1


def test_emit_call_distinct_when_direction_changes(in_memory_db):
    """A REVERSE on the same article+ticker+hour bucket should be allowed."""
    buy = _sample_call(direction="BUY")
    sell = _sample_call(direction="REVERSE")
    cid_buy = emit_call(buy, article_id="news-1", db=in_memory_db)
    cid_sell = emit_call(sell, article_id="news-1", db=in_memory_db)
    assert cid_buy != cid_sell
