"""Tests for the mf_scan_job."""
from datetime import datetime, timedelta

import pytest

from src.data.database import (
    BrainCall, PaperTrade, SchedulerJobRun, ActiveSector,
)
from src.mf.job import mf_scan_job


_MF_DISABLED_REASON = (
    "MF disabled by strict trade_guard rule: mf_scan_job emits BrainCalls with "
    "stop_loss=None/target_price=None. Re-enable when mf_scan_job sets "
    "explicit NAV stop/target."
)


def _seed_active_sectors(db, sectors):
    for s in sectors:
        db.add(ActiveSector(sector=s, enabled=True))
    db.commit()


def test_mf_scan_emits_call_and_trade_per_active_sector(in_memory_db, monkeypatch):
    _seed_active_sectors(in_memory_db, ["IT", "Energy"])

    # Fake picks: one per sector
    fake_picks = {
        "IT": {"scheme_code": "118780", "scheme_name": "Tata Digital India",
               "amc": "Tata", "category": "sector_it", "sector": "IT",
               "sharpe": 1.85, "latest_nav": 38.42},
        "Energy": {"scheme_code": "118822", "scheme_name": "Tata Resources",
                   "amc": "Tata", "category": "sector_energy", "sector": "Energy",
                   "sharpe": 1.42, "latest_nav": 68.20},
    }
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Energy"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: fake_picks.get(sector))

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    trades = in_memory_db.query(PaperTrade).all()
    assert len(calls) == 2
    assert len(trades) == 2

    by_scheme = {c.mf_scheme_code: c for c in calls}
    assert "118780" in by_scheme
    assert "118822" in by_scheme

    it_call = by_scheme["118780"]
    assert it_call.asset_class == "mf"
    assert it_call.direction == "BUY"
    assert it_call.tier_depth == 1
    assert it_call.tier_conflict == "Confirmed"
    assert it_call.sector == "IT"
    assert it_call.generated_by == "mf_scan"
    assert it_call.time_horizon_days == 90
    # NAV-based stop/target: 38.42 * 0.92 stop, 38.42 * 1.30 target
    assert it_call.stop_loss == pytest.approx(38.42 * 0.92)
    assert it_call.target_price == pytest.approx(38.42 * 1.30)
    assert it_call.sharpe_at_pick == 1.85

    it_trade = next(t for t in trades if t.mf_scheme_code == "118780")
    assert it_trade.asset_class == "mf"
    assert it_trade.notional_inr == 10000.0
    assert it_trade.entry_price == 38.42
    assert abs(it_trade.quantity - (10000.0 / 38.42)) < 0.001
    # 90-day expiry
    delta = it_trade.expires_at - it_trade.opened_at
    assert 89 <= delta.days <= 90


def test_mf_scan_skips_sector_with_no_eligible_fund(in_memory_db, monkeypatch):
    """A sector with no eligible funds (e.g., Aviation) emits nothing for that sector."""
    _seed_active_sectors(in_memory_db, ["IT", "Aviation"])
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Aviation"])
    monkeypatch.setattr(
        "src.mf.job.pick_top_for_sector",
        lambda sector, db: (
            {"scheme_code": "118780", "scheme_name": "Tata Digital India",
             "amc": "Tata", "category": "sector_it", "sector": "IT",
             "sharpe": 1.85, "latest_nav": 38.42}
            if sector == "IT" else None
        ),
    )

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].sector == "IT"


def test_mf_scan_records_run_with_summary(in_memory_db, monkeypatch):
    _seed_active_sectors(in_memory_db, ["IT"])
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr(
        "src.mf.job.pick_top_for_sector",
        lambda sector, db: {
            "scheme_code": "118780", "scheme_name": "Tata Digital India",
            "amc": "Tata", "category": "sector_it", "sector": "IT",
            "sharpe": 1.85, "latest_nav": 38.42,
        },
    )

    mf_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="mf_scan").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "Tata Digital India" in runs[0].summary
    assert "1.85" in runs[0].summary or "1.8" in runs[0].summary


def test_mf_scan_handles_zero_active_sectors(in_memory_db, monkeypatch):
    """No active sectors → no picks, no error."""
    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors", lambda db: [])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector",
                        lambda sector, db: None)

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 0
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"


def test_mf_scan_continues_on_per_sector_failure(in_memory_db, monkeypatch):
    """If pick_top_for_sector raises for one sector, other sectors still work."""
    _seed_active_sectors(in_memory_db, ["IT", "Energy"])

    def fake_pick(sector, db):
        if sector == "IT":
            raise RuntimeError("mfapi.in down")
        return {"scheme_code": "118822", "scheme_name": "Tata Resources",
                "amc": "Tata", "category": "sector_energy", "sector": "Energy",
                "sharpe": 1.42, "latest_nav": 68.20}

    monkeypatch.setattr("src.mf.job.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.mf.job.get_active_sectors",
                        lambda db: ["IT", "Energy"])
    monkeypatch.setattr("src.mf.job.pick_top_for_sector", fake_pick)

    mf_scan_job()

    calls = in_memory_db.query(BrainCall).all()
    assert len(calls) == 1
    assert calls[0].sector == "Energy"


def test_mf_scan_skips_when_mf_cap_exceeded(in_memory_db, monkeypatch):
    """When MF exposure is at cap, new MF picks are skipped, not opened."""
    from src.mf import job as mf_job
    from src.ledger.allocation_guard import CAPS
    from src.data.database import PaperTrade, SchedulerJobRun, ActiveSector
    from uuid import uuid4

    # Pre-fill MF exposure to exact cap (₹2L)
    in_memory_db.add(PaperTrade(
        trade_id=uuid4().hex, call_id=uuid4().hex, ticker="PRE-MF",
        direction="BUY", notional_inr=CAPS["mf"], entry_price=100.0,
        quantity=CAPS["mf"] / 100.0, status="open", asset_class="mf",
    ))
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    monkeypatch.setattr(mf_job, "SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(mf_job, "get_active_sectors", lambda db: ["IT"])
    monkeypatch.setattr(mf_job, "pick_top_for_sector",
                        lambda sector, db: {
                            "scheme_code": "120010",
                            "scheme_name": "Test Equity Fund",
                            "category": "sector_it",
                            "latest_nav": 100.0,
                            "sharpe": 1.5,
                        })

    mf_job.mf_scan_job()

    # No new MF trade was opened for "120010"
    new_trades = in_memory_db.query(PaperTrade).filter_by(
        ticker="120010", status="open").all()
    assert len(new_trades) == 0

    # Run summary records cap_exceeded
    last_run = (in_memory_db.query(SchedulerJobRun)
                .filter_by(job_name="mf_scan")
                .order_by(SchedulerJobRun.started_at.desc()).first())
    assert "cap_exceeded" in (last_run.summary or "")
