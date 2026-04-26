"""Tests for the proactive_scan job."""
from unittest.mock import MagicMock
from uuid import uuid4

from src.data.database import BrainCall, SchedulerJobRun
from src.scheduler.jobs import proactive_scan_job


def test_proactive_scan_emits_per_active_sector(in_memory_db, monkeypatch):
    """For each active sector, run MarketScanner over its tickers and emit calls."""
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT", "Energy"],
    )

    fake_scan_results = {
        "IT":     [{"ticker": "TCS.NS",     "final_score": 7.5, "recommendation": "BUY",
                    "trend": "Bullish", "reasoning": "tech strong"}],
        "Energy": [{"ticker": "RELIANCE.NS","final_score": 7.0, "recommendation": "BUY",
                    "trend": "Bullish", "reasoning": "energy strong"}],
    }

    def fake_market_scanner_factory(tickers):
        sector = "IT" if "TCS.NS" in tickers else "Energy"
        m = MagicMock()
        m.run_scan = MagicMock(return_value=fake_scan_results[sector])
        return m

    monkeypatch.setattr(
        "src.scheduler.jobs.MarketScanner",
        fake_market_scanner_factory,
    )
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS"] if s == "IT" else ["RELIANCE.NS"],
    )

    proactive_scan_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 2
    by_ticker = {r.ticker: r for r in rows}
    assert by_ticker["TCS.NS"].generated_by == "proactive"
    assert by_ticker["TCS.NS"].sector == "IT"
    assert by_ticker["RELIANCE.NS"].generated_by == "proactive"
    assert by_ticker["RELIANCE.NS"].sector == "Energy"


def test_proactive_scan_records_per_sector_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT"],
    )
    fake_scanner = MagicMock()
    fake_scanner.run_scan = MagicMock(return_value=[])
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS", "INFY.NS"],
    )

    proactive_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="proactive_scan").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "IT: 0 calls" in runs[0].summary


def test_proactive_scan_partial_on_per_sector_failure(in_memory_db, monkeypatch):
    """If one sector fails but others succeed, status is 'partial'."""
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.get_active_sectors",
        lambda db: ["IT", "Energy"],
    )

    def fake_market_scanner_factory(tickers):
        m = MagicMock()
        if "RELIANCE.NS" in tickers:
            m.run_scan = MagicMock(side_effect=RuntimeError("yfinance throttle"))
        else:
            m.run_scan = MagicMock(return_value=[])
        return m

    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", fake_market_scanner_factory)
    monkeypatch.setattr(
        "src.scheduler.jobs._tickers_for_sector",
        lambda s: ["TCS.NS"] if s == "IT" else ["RELIANCE.NS"],
    )

    proactive_scan_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(
        job_name="proactive_scan").all()
    assert runs[0].status == "partial"
    assert "Energy" in runs[0].summary
    assert "failed" in runs[0].summary.lower()
