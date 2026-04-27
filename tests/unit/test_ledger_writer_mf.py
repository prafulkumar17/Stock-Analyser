"""Tests for MF rendering in the Excel ledger."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id, asset_class="equity"):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker="X", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345, asset_class=asset_class,
    )
    db.add(c); db.commit()


def _open_mf_trade(db, trade_id, call_id, scheme_code, scheme_name,
                   sharpe=1.85, sector="IT"):
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker=scheme_code, direction="BUY",
        sector=sector, tier=1, conflict_bucket="Confirmed", generated_by="mf_scan",
        notional_inr=10000.0, entry_price=38.42, quantity=260.32,
        stop_loss=None, target_price=None, time_horizon_days=90,
        expires_at=datetime.utcnow() + timedelta(days=90),
        opened_at=datetime.utcnow(), status="open",
        current_price=40.50, unrealized_pnl_inr=541.61,
        asset_class="mf", mf_scheme_code=scheme_code, mf_scheme_name=scheme_name,
        mf_category="sector_it", sharpe_at_pick=sharpe,
    )
    db.add(t); db.commit()
    return t


def test_workbook_has_mf_picks_sheet(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    assert "MF Picks" in wb.sheetnames


def test_open_positions_sheet_has_asset_class_column(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Open Positions"][1]]
    assert "asset_class" in headers


def test_closed_positions_sheet_has_asset_class_column(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    headers = [c.value for c in wb["Closed Positions"][1]]
    assert "asset_class" in headers


def test_mf_picks_sheet_lists_mf_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c1", asset_class="mf")
    _open_mf_trade(in_memory_db, "t1", "c1",
                   scheme_code="118780",
                   scheme_name="Tata Digital India Fund - Direct Growth")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["MF Picks"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 1 data row
    assert len(rows) == 2
    headers = rows[0]
    assert "scheme_code" in headers
    assert "scheme_name" in headers
    assert "sharpe_at_pick" in headers
    assert "entry_nav" in headers
    assert "current_nav" in headers
    # Verify the scheme name appears
    data_row = rows[1]
    assert "118780" in data_row
    assert any("Tata Digital India" in str(c) for c in data_row if c)


def test_per_cell_summary_excludes_mf_trades(in_memory_db, tmp_path):
    """Per-Cell Summary should remain equity-only."""
    _seed_brain_call(in_memory_db, "c-mf", asset_class="mf")
    _open_mf_trade(in_memory_db, "t-mf", "c-mf",
                   scheme_code="118780", scheme_name="Tata Digital India")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    # The MF position should NOT be counted in the T1/Confirmed cell
    # Find the T1/Confirmed row and check total_trades is 0 (no equity trades seeded)
    for r in rows[1:]:
        if r[0] == "T1/Confirmed":
            assert r[1] == 0  # total_trades column
            break
