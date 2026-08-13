"""
One-off flatten for REVERSE positions opened with long-shaped levels.

Those positions were opened while `evaluate_exit` ignored REVERSE entirely, so
they carry a stop BELOW entry on a short. Once REVERSE is exited as a short,
`current_price >= stop_loss` is true immediately and the position would "stop
out" at a level that is actually a PROFIT for a short — booking a fabricated
gain. They must be flattened at the live price before the fix goes live.
"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger import PaperTradeLedger


def _open_trade(db, *, direction="REVERSE", entry=506.50, stop=432.0,
                target=565.0, trade_id=None):
    tid = trade_id or uuid4().hex
    t = PaperTrade(
        trade_id=tid, call_id=f"c-{tid}", ticker="DEEPINDS.NS",
        direction=direction, status="open", asset_class="equity",
        entry_price=entry, quantity=19.0, notional_inr=entry * 19,
        stop_loss=stop, target_price=target, opened_at=datetime.utcnow(),
        expires_at=datetime.utcnow() + timedelta(days=5),
    )
    db.add(t); db.commit()
    return t


def test_flatten_books_pnl_at_the_live_price_not_the_stop(in_memory_db):
    """Price ran to 598 on a short entered at 506.50 — that is a real loss."""
    t = _open_trade(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)

    ledger.close_for_level_bugfix(t, current_price=598.00)

    assert t.exit_price == pytest.approx(598.00)
    assert t.realized_pnl_inr == pytest.approx((506.50 - 598.00) * 19.0)
    assert t.realized_pnl_inr < 0


def test_flatten_uses_a_status_excluded_from_the_scorecard(in_memory_db):
    from src.analysis.performance_report import CLOSED_STATUSES
    t = _open_trade(in_memory_db)

    PaperTradeLedger(in_memory_db).close_for_level_bugfix(t, current_price=598.0)

    assert t.status == "closed_reverse_bugfix"
    assert t.status not in CLOSED_STATUSES


def test_flatten_is_idempotent_on_an_already_closed_trade(in_memory_db):
    t = _open_trade(in_memory_db)
    ledger = PaperTradeLedger(in_memory_db)
    ledger.close_for_level_bugfix(t, current_price=598.0)
    first = t.realized_pnl_inr

    ledger.close_for_level_bugfix(t, current_price=10.0)

    assert t.realized_pnl_inr == first


def test_flatten_at_a_profit_is_booked_honestly(in_memory_db):
    """A short whose underlying FELL really is in profit — don't zero it."""
    t = _open_trade(in_memory_db)

    PaperTradeLedger(in_memory_db).close_for_level_bugfix(t, current_price=480.0)

    assert t.realized_pnl_inr == pytest.approx((506.50 - 480.0) * 19.0)
    assert t.realized_pnl_inr > 0
