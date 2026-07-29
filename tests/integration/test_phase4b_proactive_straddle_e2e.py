"""End-to-end: option_proactive_job proposes 4 legs (NIFTY+BankNIFTY × CE+PE);
approving all 4 opens 4 paper trades sharing straddle ids."""
from datetime import datetime, date, timedelta
from uuid import uuid4

import pytest

from src.data.database import BrainCall, PaperTrade, TradeProposal
from src.options.approval import approve_proposal
from src.options.chain_fetcher import OptionSnapshot
from src.options.proactive_job import option_proactive_job


def _snap(premium: float, spot: float = None, option_type: str = "CE") -> OptionSnapshot:
    # A real delta and spot are required now — legs without Greeks are rejected
    # as illiquid rather than given a flat band. This test only cares about
    # straddle grouping, so `spot` is just the strike (zero intrinsic, no drift).
    return OptionSnapshot(
        premium=premium, underlying_spot=spot, iv=14.0,
        delta=0.5 if option_type == "CE" else -0.5,
        gamma=None, theta=None, vega=None, oi=None, volume=None,
        bid=None, ask=None,
    )


@pytest.mark.integration
def test_proactive_opens_4_legs_with_shared_straddle_ids(
    in_memory_db, monkeypatch,
):
    expiry = date.today() + timedelta(days=20)

    def fake_spot(u):
        return {"NIFTY": 23000.0, "BANKNIFTY": 49500.0}[u]

    def fake_snapshot(u, s, e, t):
        return _snap({"CE": 200.0, "PE": 150.0}[t], s, t)

    monkeypatch.setattr("src.options.proactive_job.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.options.proactive_job.get_underlying_spot",
                        fake_spot)
    # option_proactive_job prices via get_option_snapshot (not the thin
    # get_option_premium wrapper) — mock the function actually called.
    monkeypatch.setattr("src.options.proactive_job.get_option_snapshot",
                        fake_snapshot)
    monkeypatch.setattr("src.options.proactive_job._monthly_expiry",
                        lambda u, today: expiry)

    option_proactive_job()

    # Verify: 4 pending proposals created (proactive no longer opens trades
    # directly — approval does, at a fresh premium).
    proposals = in_memory_db.query(TradeProposal).filter_by(
        asset_class="option").all()
    assert len(proposals) == 4
    assert all(p.status == "pending" for p in proposals)
    assert in_memory_db.query(PaperTrade).filter_by(asset_class="option").count() == 0

    # Approve every leg at the same fresh premiums.
    monkeypatch.setattr("src.options.approval.get_option_snapshot", fake_snapshot)
    for p in proposals:
        res = approve_proposal(in_memory_db, p.proposal_id)
        assert res.ok, res.reason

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
