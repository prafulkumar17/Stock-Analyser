"""End-to-end: proactive_scan should emit BrainCall rows tagged generated_by='proactive'."""
from unittest.mock import MagicMock

import pytest

from src.data.database import ActiveSector, BrainCall
from src.scheduler.jobs import proactive_scan_job


@pytest.mark.integration
def test_proactive_scan_e2e_emits_for_active_it_sector(in_memory_db, monkeypatch):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    # Fake MarketScanner returning a strong BUY for INFY
    fake_scanner = MagicMock()
    fake_scanner.run_scan.return_value = [
        {"ticker": "INFY.NS", "final_score": 7.5,
         "recommendation": "BUY", "trend": "Bullish",
         "reasoning": "Strong technicals + earnings momentum"}
    ]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)

    proactive_scan_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1
    assert rows[0].ticker == "INFY.NS"
    assert rows[0].sector == "IT"
    assert rows[0].generated_by == "proactive"
    assert rows[0].direction == "BUY"
