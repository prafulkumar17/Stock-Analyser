"""MFE/MAE excursion tracking (ledger) + R-multiple summary (report)."""
from types import SimpleNamespace

import src.notifier.ledger as ledgermod
from src.data.database import BrainCall
from src.notifier.ledger import PaperTradeLedger
from src.analysis.performance_report import risk_multiple_summary


def test_evaluate_exit_tracks_mfe_and_mae(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_close", lambda *a, **k: None)
    monkeypatch.setattr(ledgermod, "MAX_STOP_PCT", 0.99)
    monkeypatch.setattr(ledgermod, "MIN_STOP_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "MAX_TARGET_PCT", 0.99)
    # This test exercises MFE/MAE tracking across a favorable-then-adverse
    # round trip, not exit policy. Peak +400 on 5000 notional (8%) would arm
    # both trail tiers, and an armed trail would legitimately close the
    # position at the adverse mark (-250, below the 240 floor) before the
    # assertions below ever run. Disable both tiers so this test only ever
    # observes excursion tracking.
    monkeypatch.setattr(ledgermod, "TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(ledgermod, "TRAIL_ARM_PCT", 0.0)
    bc = BrainCall(call_id="c1", article_id="a1", ticker="X.NS", direction="BUY",
                   tier_depth=1, tier_conflict="Confirmed", conviction=0.9,
                   hour_bucket=9, stop_loss=90.0, target_price=130.0,
                   asset_class="equity")
    db.add(bc); db.commit()

    ledger = PaperTradeLedger(db)
    t = ledger.open_trade(bc, current_price=100.0)  # floor(10000/100)=100, cap 50
    assert t.quantity == 50

    # favorable move to 108 (no exit; target is 130): MFE = (108-100)*50 = 400
    assert ledger.evaluate_exit(t, current_price=108.0) is False
    # adverse move to 95 (no exit; stop is 90): MAE = (95-100)*50 = -250
    assert ledger.evaluate_exit(t, current_price=95.0) is False

    assert t.mfe_inr == 400.0
    assert t.mae_inr == -250.0


def _rt(entry, stop, qty, pnl, mfe, mae):
    return SimpleNamespace(entry_price=entry, stop_loss=stop, quantity=qty,
                           realized_pnl_inr=pnl, mfe_inr=mfe, mae_inr=mae)


def test_risk_multiple_summary_values():
    # risk = |100-90| * 10 = 100 per trade
    trades = [
        _rt(100, 90, 10, pnl=200, mfe=250, mae=-40),    # winner: +2R, mfe 2.5R, mae -0.4R
        _rt(100, 90, 10, pnl=-100, mfe=80, mae=-120),   # loser:  -1R, mfe 0.8R, mae -1.2R
    ]
    s = risk_multiple_summary(trades)
    assert s["n"] == 2
    assert s["expectancy_R"] == 0.5           # (2 + -1) / 2
    assert s["avg_mfe_R"] == (2.5 + 0.8) / 2
    assert s["winners_avg_mae_R"] == -0.4     # only the winner's MAE
    assert s["losers_avg_mfe_R"] == 0.8       # only the loser's MFE


def test_risk_multiple_summary_skips_no_stop_or_no_excursion():
    trades = [
        _rt(100, None, 10, pnl=50, mfe=None, mae=None),   # no stop -> skipped
        _rt(100, 100, 10, pnl=50, mfe=10, mae=-5),        # zero risk -> skipped
    ]
    assert risk_multiple_summary(trades) is None
