"""Verify Phase 3 schema: PaperTrade + EmailLog tables."""
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from src.data.database import (
    BrainCall, PaperTrade, EmailLog,
)


def _seed_brain_call(db, call_id="call-1", ticker="TCS.NS"):
    """Helper: insert a BrainCall row so PaperTrade FK has something to point at."""
    c = BrainCall(
        call_id=call_id, article_id="art-1", ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(c); db.commit()
    return c


def test_paper_trade_basic_insert(in_memory_db):
    _seed_brain_call(in_memory_db, "call-1", "TCS.NS")
    t = PaperTrade(
        trade_id="tid-1", call_id="call-1",
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        stop_loss=3700.0, target_price=3900.0, time_horizon_days=5,
        expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t); in_memory_db.commit()

    fetched = in_memory_db.query(PaperTrade).filter_by(trade_id="tid-1").one()
    assert fetched.status == "open"  # default
    assert fetched.exit_price is None


def test_paper_trade_unique_call_id(in_memory_db):
    """One pseudo-trade per brain_call enforced via UNIQUE."""
    _seed_brain_call(in_memory_db, "call-1", "TCS.NS")
    t1 = PaperTrade(
        trade_id="tid-1", call_id="call-1",
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        time_horizon_days=5, expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t1); in_memory_db.commit()

    t2 = PaperTrade(
        trade_id="tid-2", call_id="call-1",  # same call_id
        ticker="TCS.NS", direction="BUY", sector="IT",
        tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=3800.0, quantity=2.63,
        time_horizon_days=5, expires_at=datetime.utcnow(),
    )
    in_memory_db.add(t2)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()


def test_email_log_basic_insert(in_memory_db):
    e = EmailLog(
        email_type="instant_call", recipient="x@y.com",
        subject="[BRAIN] BUY TCS.NS", related_call_id="call-1", status="sent",
    )
    in_memory_db.add(e); in_memory_db.commit()
    assert e.id is not None
    assert e.error is None


def test_email_log_digest_date(in_memory_db):
    """Digest dedup uses digest_date column."""
    e = EmailLog(
        email_type="daily_digest", recipient="x@y.com",
        subject="[BRAIN] Daily digest 2026-04-26",
        digest_date="2026-04-26", status="sent",
    )
    in_memory_db.add(e); in_memory_db.commit()
    fetched = in_memory_db.query(EmailLog).filter_by(digest_date="2026-04-26").one()
    assert fetched.email_type == "daily_digest"
