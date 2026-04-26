"""
Cost regression for proactive_scan: 50 IT tickers should produce <= 250 LLM calls.

Each ticker triggers run_analysis() which makes ~4 LLM calls. 50 * 4 = 200,
+ 50 headroom = 250 cap.

Here we mock MarketScanner entirely so the count is 0 — the test catches
regressions where someone introduces extra LLM calls in the proactive path.
"""
from unittest.mock import patch, MagicMock

import pytest

from src.data.database import ActiveSector
from src.scheduler.jobs import proactive_scan_job


@pytest.mark.cost
def test_proactive_scan_under_250_calls(in_memory_db, patched_llm, monkeypatch):
    in_memory_db.add(ActiveSector(sector="IT", enabled=True))
    in_memory_db.commit()

    # 50 fake IT tickers (we patch MarketScanner so the actual tickers don't matter)
    fake_scanner = MagicMock()
    fake_scanner.run_scan.return_value = [
        {"ticker": f"FAKE{i}.NS", "final_score": 5.5,
         "recommendation": "HOLD",  # Below the 6.5 emit threshold -> no DB writes
         "trend": "Sideways", "reasoning": "x"}
        for i in range(50)
    ]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.MarketScanner", lambda t: fake_scanner)
    monkeypatch.setattr("src.scheduler.jobs._tickers_for_sector",
                        lambda s: [f"FAKE{i}.NS" for i in range(50)])

    proactive_scan_job()

    assert len(patched_llm.calls) <= 250, (
        f"proactive_scan made {len(patched_llm.calls)} LLM calls; "
        f"expected <= 250"
    )
    print(f"\n[cost] proactive_scan over 50 tickers -> {len(patched_llm.calls)} brain LLM calls")
