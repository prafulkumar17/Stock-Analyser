"""One-time model-reset close: flatten the book, excluded from the scorecard."""
from datetime import datetime

import src.notifier.ledger as ledgermod
from src.data.database import PaperTrade
from src.notifier.ledger import PaperTradeLedger


def test_close_for_model_reset_books_pnl_and_is_idempotent(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_close", lambda *a, **k: None)
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="X.NS", direction="BUY",
        status="open", asset_class="equity", entry_price=100.0,
        quantity=10, notional_inr=1000.0, opened_at=datetime.utcnow(),
    )
    db.add(t); db.commit()

    PaperTradeLedger(db).close_for_model_reset(t, current_price=110.0)
    assert t.status == "closed_model_reset"
    assert t.exit_reason == "closed_model_reset"
    assert t.realized_pnl_inr == 100.0  # (110-100)*10

    # second call is a no-op (not open anymore)
    PaperTradeLedger(db).close_for_model_reset(t, current_price=200.0)
    assert t.realized_pnl_inr == 100.0


def test_model_reset_status_excluded_from_scorecard():
    from src.analysis.performance_report import CLOSED_STATUSES
    assert "closed_model_reset" not in CLOSED_STATUSES
