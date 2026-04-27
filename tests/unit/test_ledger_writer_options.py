"""Tests for Options sheet in the Excel ledger."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import BrainCall, PaperTrade
from src.notifier.ledger_writer import write_ledger_workbook


def _seed_brain_call(db, call_id, asset_class="option"):
    expiry = date.today() + timedelta(days=10)
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=10, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="option_translation", hour_bucket=12345,
        asset_class=asset_class,
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()


def _open_option_trade(db, trade_id, call_id, sid=None):
    expiry = date.today() + timedelta(days=10)
    t = PaperTrade(
        trade_id=trade_id, call_id=call_id,
        ticker=f"NIFTY-23000-CE-{expiry.isoformat()}", direction="BUY",
        sector="IT", tier=1, conflict_bucket="Confirmed",
        generated_by="option_translation",
        notional_inr=100*50, entry_price=100.0, quantity=50.0,
        stop_loss=None, target_price=None, time_horizon_days=10,
        expires_at=datetime.combine(expiry - timedelta(days=1), datetime.min.time()),
        opened_at=datetime.utcnow(), status="open",
        current_price=130.0, unrealized_pnl_inr=1500.0,
        asset_class="option",
        option_underlying="NIFTY", option_type="CE",
        option_strike=23000.0, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
        straddle_id=sid,
    )
    db.add(t); db.commit()
    return t


def test_workbook_has_options_sheet(in_memory_db, tmp_path):
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    assert "Options" in wb.sheetnames


def test_options_sheet_lists_option_trades(in_memory_db, tmp_path):
    _seed_brain_call(in_memory_db, "c-opt-1", asset_class="option")
    _open_option_trade(in_memory_db, "t-opt-1", "c-opt-1")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    sheet = wb["Options"]
    rows = list(sheet.iter_rows(values_only=True))
    # Header + 1 data row
    assert len(rows) == 2
    headers = rows[0]
    assert "underlying" in headers
    assert "strike" in headers
    assert "expiry" in headers
    assert "option_type" in headers
    assert "entry_premium" in headers
    assert "current_premium" in headers
    assert "lot_size" in headers
    assert "lots" in headers
    assert "straddle_id" in headers
    # Verify data row contains the option fields
    assert "NIFTY" in rows[1]
    assert 23000.0 in rows[1]


def test_per_cell_summary_excludes_options(in_memory_db, tmp_path):
    """Per-Cell Summary stays equity-only — options excluded."""
    _seed_brain_call(in_memory_db, "c-opt", asset_class="option")
    _open_option_trade(in_memory_db, "t-opt", "c-opt")

    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))

    wb = load_workbook(out)
    rows = list(wb["Per-Cell Summary"].iter_rows(values_only=True))
    for r in rows[1:]:
        if r[0] == "T1/Confirmed":
            assert r[1] == 0  # total_trades
            break


def test_workbook_has_6_sheets(in_memory_db, tmp_path):
    """All previous sheets + the new Options sheet."""
    out = tmp_path / "ledger.xlsx"
    write_ledger_workbook(in_memory_db, str(out))
    wb = load_workbook(out)
    expected = ["Open Positions", "Closed Positions", "Per-Cell Summary",
                "Daily Equity Curve", "MF Picks", "Options"]
    assert wb.sheetnames == expected
