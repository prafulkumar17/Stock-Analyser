"""Options must record MFE/MAE like equity does — calibration needs it.

performance_report already consumes mfe_inr/mae_inr, and ledger._update_excursion
populates them for equity. The option path never did, so every option trade
closed with both columns NULL and there was no way to ask "how far did this
trade actually run before it was stopped?".
"""
from datetime import date, datetime, timedelta

import pytest

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import evaluate_exit_option


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.0)  # keep decay out of it
    # This file exercises excursion tracking (mfe_inr/mae_inr), not exit
    # policy. Zero out both option-trail arms so a big favourable mark
    # followed by a pullback (e.g. 200 then 120 in the test below) doesn't
    # get closed out by the trail before the excursion assertions run.
    monkeypatch.setattr(helpers, "OPTION_TRAIL_BE_ARM_PCT", 0.0)
    monkeypatch.setattr(helpers, "OPTION_TRAIL_ARM_PCT", 0.0)


def _trade(db, premium=150.0):
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="NIFTY-24000-CE", direction="BUY",
        status="open", asset_class="option", entry_price=premium,
        quantity=100.0, notional_inr=premium * 100, opened_at=datetime.utcnow(),
        stop_loss=88.0, target_price=274.0,
        option_underlying="NIFTY", option_type="CE", option_strike=24000.0,
        option_expiry=date.today() + timedelta(days=6),
    )
    db.add(t); db.commit()
    return t


def test_favourable_excursion_is_recorded(in_memory_db):
    t = _trade(in_memory_db)
    evaluate_exit_option(in_memory_db, t, current_premium=200.0)
    assert t.mfe_inr == (200.0 - 150.0) * 100.0


def test_adverse_excursion_is_recorded(in_memory_db):
    t = _trade(in_memory_db)
    evaluate_exit_option(in_memory_db, t, current_premium=120.0)
    assert t.mae_inr == (120.0 - 150.0) * 100.0


def test_excursions_keep_the_extremes_not_the_latest_mark(in_memory_db):
    """The whole point: remember the best and worst the trade ever saw."""
    t = _trade(in_memory_db)
    for premium in (200.0, 120.0, 160.0, 95.0, 155.0):
        evaluate_exit_option(in_memory_db, t, current_premium=premium)

    assert t.status == "open"
    assert t.mfe_inr == (200.0 - 150.0) * 100.0   # best was 200
    assert t.mae_inr == (95.0 - 150.0) * 100.0    # worst was 95


def test_excursion_survives_the_close(in_memory_db):
    """A stopped-out trade must still show how far in profit it had been —
    that is exactly the signal for judging whether the stop was too tight."""
    t = _trade(in_memory_db)
    evaluate_exit_option(in_memory_db, t, current_premium=250.0)   # ran up first
    evaluate_exit_option(in_memory_db, t, current_premium=80.0)    # then stopped

    assert t.status == "closed_stop"
    assert t.mfe_inr == (250.0 - 150.0) * 100.0
