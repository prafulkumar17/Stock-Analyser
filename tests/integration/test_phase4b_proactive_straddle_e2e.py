"""End-to-end: option_proactive_job opens 4 paper trades (NIFTY+BankNIFTY × CE+PE)."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade
from src.options.proactive_job import option_proactive_job


@pytest.mark.integration
def test_proactive_opens_4_legs_with_shared_straddle_ids(
    in_memory_db, monkeypatch,
):
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_premium(u, s, e, t):
        return {"CE": 200.0, "PE": 150.0}[t]

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    monkeypatch.setattr("src.options.proactive_job.get_option_premium",
                        fake_premium)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    trades = in_memory_db.query(PaperTrade).filter_by(asset_class="option").all()
    assert len(trades) == 4

    # Group by straddle_id; each underlying should have 2 legs sharing a sid
    by_sid: dict = {}
    for t in trades:
        by_sid.setdefault(t.straddle_id, []).append(t)
    assert len(by_sid) == 2  # 2 distinct straddles
    for sid, legs in by_sid.items():
        types = {leg.option_type for leg in legs}
        assert types == {"CE", "PE"}
        # Both legs same underlying, strike, expiry
        underlyings = {leg.option_underlying for leg in legs}
        strikes = {leg.option_strike for leg in legs}
        expiries = {leg.option_expiry for leg in legs}
        assert len(underlyings) == 1
        assert len(strikes) == 1
        assert len(expiries) == 1
