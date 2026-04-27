"""Tests for the openpyxl 4-sheet ledger writer."""
from datetime import datetime, timedelta, date
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id):
    c = BrainCall(
        call_id=call_id, article_id=call_id, ticker="TCS.NS", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(c); db.commit()


def _open_trade(db, trade_id, call_id, ticker="TCS.NS", direction="BUY",
                tier=1, conflict="Confirmed", entry=100.0):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker=ticker, direction=direction,
        sector="IT", tier=tier, conflict_bucket=conflict, generated_by="news_event",
        notional_inr=10000.0, entry_price=entry, quantity=100.0,
        stop_loss=90.0, target_price=110.0, time_horizon_days=5,
        expires_at=datetime.utcnow() + timedelta(days=5),
        opened_at=datetime.utcnow(), status="open",
        current_price=105.0, unrealized_pnl_inr=500.0,
    )
    db.add(t); db.commit()
    return t


def _closed_trade(db, trade_id, call_id, pnl=200.0, reason="closed_target"):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker="INFY.NS", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed", generated_by="news_event",
        notional_inr=10000.0, entry_price=1500.0, quantity=6.67,
        stop_loss=1450.0, target_price=1530.0, time_horizon_days=5,
        expires_at=datetime.utcnow() - timedelta(days=1),
        opened_at=datetime.utcnow() - timedelta(days=2),
        status=reason, exit_reason=reason, closed_at=datetime.utcnow(),
        exit_price=1530.0, realized_pnl_inr=pnl, realized_pnl_pct=pnl / 10000.0,
        current_price=1530.0,
    )
    db.add(t); db.commit()
    return t


def test_writer_creates_6_sheets(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _open_trade(in_memory_db, "t1", "c1")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    assert wb.sheetnames == [
        "Open Positions", "Closed Positions", "Per-Cell Summary",
        "Daily Equity Curve", "MF Picks", "Options",
    ]


def test_open_positions_sheet_has_correct_headers(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Open Positions"][1]]
    assert "trade_id" in headers
    assert "ticker" in headers
    assert "direction" in headers
    assert "entry_price" in headers
    assert "current_price" in headers
    assert "unrealized_pnl_inr" in headers
    assert "days_open" in headers


def test_open_positions_sheet_lists_open_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _open_trade(in_memory_db, "t1", "c1", ticker="TCS.NS")
    _seed_brain_call(in_memory_db, "c2")
    _open_trade(in_memory_db, "t2", "c2", ticker="INFY.NS")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["Open Positions"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 2 data rows
    assert len(rows) == 3
    tickers_in_data = {r[2] for r in rows[1:]}  # column 3 is ticker
    assert tickers_in_data == {"TCS.NS", "INFY.NS"}


def test_closed_positions_sheet_lists_closed_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1")
    _closed_trade(in_memory_db, "t1", "c1", pnl=200.0)

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Closed Positions"].iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 closed trade
    headers = rows[0]
    assert "exit_price" in headers
    assert "exit_reason" in headers
    assert "realized_pnl_inr" in headers


def test_per_cell_summary_has_9_cells_plus_all(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    # Header + 9 cells + 1 ALL row = 11
    assert len(rows) == 11
    cell_names = [r[0] for r in rows[1:]]
    assert "T1/Confirmed" in cell_names
    assert "T2/News-only" in cell_names
    assert "T3/Conflicted" in cell_names
    assert "ALL" in cell_names


def test_atomic_write_uses_temp_then_rename(in_memory_db, tmp_path, monkeypatch):
    """Verify the writer goes via .tmp file then os.replace."""
    out = tmp_path / "ledger.xlsx"

    real_replace = __import__("os").replace
    seen = {}

    def _wrapped(src, dst):
        seen["src"] = src
        seen["dst"] = dst
        real_replace(src, dst)

    monkeypatch.setattr("os.replace", _wrapped)
    write_ledger_workbook(in_memory_db, str(out))

    assert seen["src"].endswith(".tmp")
    assert seen["dst"] == str(out)
    assert out.exists()
