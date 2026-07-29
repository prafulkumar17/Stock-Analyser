"""Manual option close: bank the P&L, keep it out of the strategy scorecard."""
from datetime import datetime

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import close_option_manually


def _open_option_trade(db, **overrides):
    fields = dict(
        trade_id="t1", call_id="c1", ticker="NIFTY-23350-CE-2026-08-04",
        direction="BUY", status="open", asset_class="option",
        entry_price=711.35, quantity=100.0, notional_inr=71135.0,
        opened_at=datetime.utcnow(),
    )
    fields.update(overrides)
    t = PaperTrade(**fields)
    db.add(t); db.commit()
    return t


def test_close_option_manually_books_realised_pnl(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)
    db = in_memory_db
    t = _open_option_trade(db)

    assert close_option_manually(db, t, exit_premium=862.45) is True

    assert t.status == "closed_manual"
    assert t.exit_reason == "closed_manual"
    assert t.exit_price == 862.45
    assert t.realized_pnl_inr == (862.45 - 711.35) * 100.0
    assert t.closed_at is not None
    assert t.unrealized_pnl_inr is None


def test_close_option_manually_is_idempotent(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)
    db = in_memory_db
    t = _open_option_trade(db)

    close_option_manually(db, t, exit_premium=862.45)
    booked = t.realized_pnl_inr

    # Re-running the one-off script must not re-book P&L at a new price.
    assert close_option_manually(db, t, exit_premium=999.0) is False
    assert t.realized_pnl_inr == booked
    assert t.exit_price == 862.45


def test_close_option_manually_mirrors_the_close_to_the_broker(
    in_memory_db, monkeypatch,
):
    db = in_memory_db
    calls = []
    monkeypatch.setattr(helpers.paper_broker, "mirror_close",
                        lambda trade, exit_reason: calls.append(exit_reason))
    t = _open_option_trade(db)

    close_option_manually(db, t, exit_premium=862.45)

    assert calls == ["closed_manual"]


def test_manual_close_status_excluded_from_scorecard():
    """These were opened by the pre-fix sizing model; their P&L is an artefact
    of the bug, not strategy skill — same rationale as closed_model_reset."""
    from src.analysis.performance_report import CLOSED_STATUSES
    assert "closed_manual" not in CLOSED_STATUSES
