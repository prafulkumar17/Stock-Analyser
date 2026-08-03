"""End-to-end Phase 3: instant call -> proposal -> approve -> open trade ->
price hits target -> close + ledger."""
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, EmailLog, PaperTrade, TradeProposal
from src.notifier.jobs import instant_emit_job, mark_to_market_job
from src.options.approval import approve_proposal


@pytest.fixture(autouse=True)
def _enable_instant_call_emails(monkeypatch):
    """Per-signal call emails ship disabled (INSTANT_CALL_EMAILS_ENABLED, off
    since 2026-08-03). These tests cover that path, so switch it on for them —
    the code must keep working if it is ever re-enabled."""
    import src.notifier.jobs as _jobs
    monkeypatch.setattr(_jobs, "INSTANT_CALL_EMAILS_ENABLED", True)



@pytest.mark.integration
def test_phase3_e2e_high_conviction_call_to_target_close(
    in_memory_db, monkeypatch, tmp_path,
):
    # Seed a high-conviction Tier-1/Confirmed call
    call = BrainCall(
        call_id="e2e-call", article_id="a1", ticker="TCS.NS", direction="BUY",
        entry_price="market", entry_window="now",
        stop_loss=3700.0, target_price=3900.0,
        time_horizon_days=5, reasoning="strong",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json='["e","T1"]',
        source_news_json='[{"title":"x","url":"u","source":"s"}]',
        per_asset_snapshot_json='{"trend":"Bullish"}',
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        timestamp=datetime.utcnow(),
    )
    in_memory_db.add(call); in_memory_db.commit()

    captured_email = {}
    def fake_send(subject, html, text):
        captured_email["subject"] = subject

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.send_html_email", fake_send)
    # Entry at 3800
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3800.0)

    instant_emit_job()

    # Verify: a pending proposal was created (emit no longer opens trades),
    # instant email sent, email logged.
    proposal = in_memory_db.query(TradeProposal).filter_by(call_id="e2e-call").one()
    assert proposal.status == "pending"
    assert proposal.proposed_entry_price == 3800.0
    assert in_memory_db.query(PaperTrade).filter_by(call_id="e2e-call").count() == 0

    assert "[BRAIN]" in captured_email["subject"]

    email = in_memory_db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id="e2e-call").one()
    assert email.status == "sent"

    # Approve at the same fresh price the emitter saw (approval re-fetches its
    # own price via src.options.approval.get_close_price).
    monkeypatch.setattr("src.options.approval.get_close_price", lambda t: 3800.0)
    result = approve_proposal(in_memory_db, proposal.proposal_id)
    assert result.ok is True

    trade = in_memory_db.query(PaperTrade).filter_by(call_id="e2e-call").one()
    assert trade.entry_price == 3800.0
    assert trade.status == "open"

    # Now: simulate price hitting target → run MTM
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda t: 3950.0)

    mark_to_market_job()

    in_memory_db.refresh(trade)
    assert trade.status == "closed_target"
    assert trade.exit_price == 3900.0
    assert trade.realized_pnl_inr > 0

    # Excel was written
    assert out.exists()
    wb = load_workbook(out)
    closed_sheet = wb["Closed Positions"]
    rows = list(closed_sheet.iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 closed trade
