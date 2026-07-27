"""Defensive direction-aware orientation of stop/target levels.

The brain occasionally emits absolute technical levels (resistance/support)
without flipping by direction. For SELL signals this used to mechanically
"target-close" every short at a loss because target_price was above entry.
``_orient_levels_by_direction`` is the swap gate inside ``PaperTradeLedger.open_trade``.
"""
from uuid import uuid4
from datetime import datetime

import pytest

import src.notifier.ledger as ledgermod
from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger import PaperTradeLedger, _orient_levels_by_direction


# ---------- Helper-level tests ----------

def test_sell_with_inverted_levels_swaps():
    """SELL with target ABOVE entry, stop BELOW entry → both swap."""
    stop, target = _orient_levels_by_direction(
        "SELL", entry=220.0, stop_loss=208.0, target_price=240.0,
    )
    assert stop == 240.0
    assert target == 208.0


def test_sell_with_correct_levels_unchanged():
    """SELL where target is already below entry and stop above → no swap."""
    stop, target = _orient_levels_by_direction(
        "SELL", entry=220.0, stop_loss=240.0, target_price=200.0,
    )
    assert stop == 240.0
    assert target == 200.0


def test_buy_with_inverted_levels_swaps():
    """BUY with target BELOW entry, stop ABOVE entry → both swap."""
    stop, target = _orient_levels_by_direction(
        "BUY", entry=100.0, stop_loss=110.0, target_price=90.0,
    )
    assert stop == 90.0
    assert target == 110.0


def test_buy_with_correct_levels_unchanged():
    stop, target = _orient_levels_by_direction(
        "BUY", entry=100.0, stop_loss=95.0, target_price=110.0,
    )
    assert stop == 95.0
    assert target == 110.0


def test_missing_level_no_swap():
    """One level missing → not enough info to validate; leave alone."""
    assert _orient_levels_by_direction("SELL", 100.0, None, 95.0) == (None, 95.0)
    assert _orient_levels_by_direction("BUY", 100.0, 95.0, None) == (95.0, None)
    assert _orient_levels_by_direction("BUY", 100.0, None, None) == (None, None)


def test_both_levels_same_side_no_swap():
    """Both above entry (e.g., trailing/scale-in style) — ambiguous, leave alone."""
    stop, target = _orient_levels_by_direction(
        "BUY", entry=100.0, stop_loss=105.0, target_price=110.0,
    )
    # 105 < 100 < 110 is FALSE (105 > 100), so the BUY inversion condition
    # (target < entry < stop) doesn't fire. Levels pass through.
    assert stop == 105.0
    assert target == 110.0


# ---------- End-to-end integration: open_trade applies the swap ----------

def _seed_call(db, direction, stop_loss, target_price, ticker="TEST.NS"):
    bc = BrainCall(
        call_id=uuid4().hex, article_id="a", ticker=ticker, direction=direction,
        entry_price="x", entry_window="x",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


def test_open_trade_swaps_inverted_sell_levels(in_memory_db, monkeypatch):
    """The exact bug-class from production: SELL TATASTEEL @ 220 with
    target=240 (above), stop=208 (below) → must persist target=208, stop=240."""
    # Wide-clamp: this test asserts the orientation swap, not the width clamp
    # (Task 2) — isolate it from that unrelated concern.
    monkeypatch.setattr(ledgermod, "MAX_STOP_PCT", 0.99)
    monkeypatch.setattr(ledgermod, "MIN_STOP_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "MAX_TARGET_PCT", 0.99)
    bc = _seed_call(in_memory_db, direction="SELL",
                    stop_loss=208.0, target_price=240.0, ticker="TATASTEEL.NS")
    ledger = PaperTradeLedger(in_memory_db)

    ledger.open_trade(bc, current_price=220.0)

    t = in_memory_db.query(PaperTrade).filter_by(call_id=bc.call_id).one()
    # After swap: target is now BELOW entry (correct for SELL profit),
    # stop is now ABOVE entry (correct for SELL stop-out)
    assert t.target_price == 208.0
    assert t.stop_loss == 240.0


def test_open_trade_leaves_correct_sell_levels_alone(in_memory_db, monkeypatch):
    # Wide-clamp: isolate from the Task 2 width clamp (see comment above).
    monkeypatch.setattr(ledgermod, "MAX_STOP_PCT", 0.99)
    monkeypatch.setattr(ledgermod, "MIN_STOP_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "MAX_TARGET_PCT", 0.99)
    bc = _seed_call(in_memory_db, direction="SELL",
                    stop_loss=240.0, target_price=200.0)
    ledger = PaperTradeLedger(in_memory_db)

    ledger.open_trade(bc, current_price=220.0)

    t = in_memory_db.query(PaperTrade).filter_by(call_id=bc.call_id).one()
    assert t.stop_loss == 240.0
    assert t.target_price == 200.0
