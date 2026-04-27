"""End-to-end Phase 4a: mf_scan_job → BrainCall + PaperTrade → mark_to_market → Excel."""
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from src.data.database import (
    ActiveSector, BrainCall, PaperTrade,
)
from src.mf.job import mf_scan_job
from src.notifier.jobs import mark_to_market_job


@pytest.mark.integration
def test_phase4a_e2e_scan_and_mtm(in_memory_db, monkeypatch, tmp_path):
    # Seed active sectors
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    fake_pick = {
        "scheme_code": "118780",
        "scheme_name": "Tata Digital India Fund - Direct Growth",
        "amc": "Tata", "category": "sector_it", "sector": "IT",
        "sharpe": 1.85, "latest_nav": 38.42,
    }
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: fake_pick if sector == "IT" else None)

    # 1. Run the scan
    mf_scan_job()

    # Verify: 1 BrainCall + 1 PaperTrade created
    calls = in_memory_db.query(BrainCall).filter_by(asset_class="mf").all()
    assert len(calls) == 1
    assert calls[0].mf_scheme_code == "118780"
    assert calls[0].sharpe_at_pick == 1.85
    assert calls[0].time_horizon_days == 90
    assert calls[0].stop_loss is None
    assert calls[0].target_price is None

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="mf").all()
    assert len(trades) == 1
    assert trades[0].entry_price == 38.42
    assert trades[0].mf_scheme_name == "Tata Digital India Fund - Direct Growth"
    assert trades[0].sharpe_at_pick == 1.85

    # 2. Run MTM with mocked NAV
    out = tmp_path / "ledger.xlsx"
    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(out))
    monkeypatch.setattr("src.notifier.jobs.get_nav", lambda code: 40.50)
    monkeypatch.setattr("src.notifier.jobs.get_close_price",
                        lambda t: (_ for _ in ()).throw(
                            AssertionError("yfinance called for MF!")))

    mark_to_market_job()

    in_memory_db.refresh(trades[0])
    assert trades[0].current_price == 40.50
    assert trades[0].unrealized_pnl_inr > 0
    assert trades[0].status == "open"  # not yet expired

    # 3. Verify Excel written with MF Picks sheet
    assert out.exists()
    wb = load_workbook(out)
    assert "MF Picks" in wb.sheetnames
    rows = list(wb["MF Picks"].iter_rows(values_only=True))
    assert len(rows) == 2  # header + 1 MF position
    assert any("Tata Digital India" in str(c) for c in rows[1] if c)
