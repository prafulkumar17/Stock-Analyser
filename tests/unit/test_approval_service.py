from uuid import uuid4
from zoneinfo import ZoneInfo

import src.options.approval as approval
from src.data.database import BrainCall, PaperTrade
from src.options.proposals import create_proposal

IST = ZoneInfo("Asia/Kolkata")


def _make_equity_call(db, call_id="c1", ticker="RELIANCE.NS", direction="BUY",
                       stop_loss=240.0, target_price=270.0):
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
        asset_class="equity",
    )
    db.add(c); db.commit()
    return c


def _make_pending_proposal(db, call, asset_class="equity", entry=100.0):
    return create_proposal(db, call, proposed_entry_price=entry, segment="NSE")


def test_approve_equity_opens_at_fresh_price(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    call = _make_equity_call(db, call_id="c1", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok and res.trade_id
    t = db.query(PaperTrade).filter_by(trade_id=res.trade_id).one()
    assert t.status == "open" and t.entry_price == 250.0
    assert prop.status == "approved" and prop.resulting_trade_id == res.trade_id


def test_approve_blocked_when_no_slots(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 0)
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is False and "cap" in res.reason.lower()
    assert prop.status == "pending"  # not consumed


def test_reject_marks_rejected(in_memory_db):
    db = in_memory_db
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    assert approval.reject_proposal(db, prop.proposal_id) is True
    assert prop.status == "rejected"
