from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.data.database import TradeProposal, BrainCall
from src.options.proposals import (
    session_close_expiry, create_proposal, list_pending, expire_stale,
)

IST = ZoneInfo("Asia/Kolkata")


def _make_call(db, call_id="c1", ticker="RELIANCE.NS", direction="BUY",
                asset_class="equity", stop_loss=80.0, target_price=130.0):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=ticker, direction=direction,
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class=asset_class,
    )
    db.add(c); db.commit()
    return c


def _make_option_call(db, call_id="c-opt-1", option_underlying="NIFTY",
                       direction="BUY", stop_loss=72.65, target_price=290.60):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"{option_underlying}-23000-CE", direction=direction,
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="Commodity", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying=option_underlying, option_type="CE",
        option_strike=23000.0, option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()
    return c


def test_session_close_nse_vs_mcx():
    noon = datetime(2026, 7, 17, 12, 0, tzinfo=IST)
    nse = session_close_expiry("NSE", now=noon)
    mcx = session_close_expiry("MCX", now=noon)
    # Stored as naive UTC; NSE close 15:30 IST == 10:00 UTC, MCX 23:30 IST == 18:00 UTC
    assert nse.hour == 10 and nse.minute == 0
    assert mcx.hour == 18 and mcx.minute == 0


def test_commodity_option_expires_at_mcx_close(in_memory_db):
    # Regression guard: a GOLDM option (underlying does NOT start with "MCX")
    # must still get the 23:30 MCX evening-session close, not 15:30 NSE.
    db = in_memory_db
    call = _make_option_call(db, call_id="cg", option_underlying="GOLDM")
    p = create_proposal(db, call, proposed_entry_price=100.0, segment="MCX")
    assert p.expires_at.hour == 18 and p.expires_at.minute == 0  # 23:30 IST == 18:00 UTC


def test_commodity_option_infers_mcx_segment_when_omitted(in_memory_db):
    # Regression guard: when the caller doesn't pass segment explicitly,
    # _infer_segment must still classify a GOLDM underlying (does NOT start
    # with "MCX") as the MCX evening session, not fall through to NSE close.
    db = in_memory_db
    call = _make_option_call(db, call_id="cg-infer", option_underlying="GOLDM")
    p = create_proposal(db, call, proposed_entry_price=100.0)
    assert p.expires_at.hour == 18 and p.expires_at.minute == 0  # 23:30 IST == 18:00 UTC


def test_crudeoilm_option_infers_mcx_segment_when_omitted(in_memory_db):
    db = in_memory_db
    call = _make_option_call(db, call_id="cc-infer", option_underlying="CRUDEOILM")
    p = create_proposal(db, call, proposed_entry_price=100.0)
    assert p.expires_at.hour == 18 and p.expires_at.minute == 0  # 23:30 IST == 18:00 UTC


def test_create_proposal_idempotent(in_memory_db):
    db = in_memory_db
    call = _make_call(db, call_id="c1", stop_loss=80.0, target_price=130.0)
    p1 = create_proposal(db, call, proposed_entry_price=100.0, segment="NSE")
    p2 = create_proposal(db, call, proposed_entry_price=101.0, segment="NSE")
    assert p1.proposal_id == p2.proposal_id
    assert p1.proposed_target == 130.0


def test_list_pending_expires_stale(in_memory_db):
    db = in_memory_db
    call = _make_call(db, call_id="c1")
    p = create_proposal(db, call, proposed_entry_price=100.0, segment="NSE")
    p.expires_at = datetime.utcnow() - timedelta(hours=1)
    db.commit()
    assert list_pending(db) == []
    assert db.query(TradeProposal).filter_by(proposal_id=p.proposal_id).one().status == "expired"


def test_list_pending_orders_newest_first(in_memory_db):
    db = in_memory_db
    older_call = _make_call(db, call_id="c-older")
    newer_call = _make_call(db, call_id="c-newer")
    older = create_proposal(db, older_call, proposed_entry_price=100.0, segment="NSE")
    newer = create_proposal(db, newer_call, proposed_entry_price=100.0, segment="NSE")
    older.created_at = datetime(2026, 1, 1, 9, 0, 0)
    newer.created_at = datetime(2026, 1, 2, 9, 0, 0)
    db.commit()
    pending = list_pending(db)
    assert [p.proposal_id for p in pending] == [newer.proposal_id, older.proposal_id]
