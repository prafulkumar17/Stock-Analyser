"""
The theta-burn exit must not fire on near-expiry options.

theta/premium is not a constant-meaning ratio: it rises mechanically as expiry
approaches because the denominator collapses. On expiry eve a perfectly normal
ATM option shows 30-50%/day, so a 15% threshold trips on the FIRST mark after
entry and the position is sold minutes after it was bought.

Observed 2026-08-10, all four legs 1 DTE:
    NIFTY 24500 PE  entry 71.25  theta -35.21  = 49%  held 6 min  -470
    NIFTY 24550 CE  entry 97.90  theta -41.96  = 43%  held 6 min  -415
    NIFTY 24500 CE  entry 124.15 theta -41.96  = 34%  held 6 min  +320

The rule is only meaningful with enough time left for decay to be avoidable,
so it is gated below THETA_EXIT_MIN_DTE days to expiry.
"""
from datetime import date, datetime, timedelta

import pytest

import src.options.ledger_helpers as helpers
from src.data.database import PaperTrade
from src.options.ledger_helpers import evaluate_exit_option


@pytest.fixture(autouse=True)
def _no_broker_mirror(monkeypatch):
    monkeypatch.setattr(helpers.paper_broker, "mirror_close", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _theta_enabled(monkeypatch):
    """Production .env disables the rule; these tests exercise it switched on."""
    monkeypatch.setattr(helpers, "THETA_EXIT_PCT", 0.15)


@pytest.fixture(autouse=True)
def _mid_session(monkeypatch):
    """Pin the clock to 11:00 IST today.

    These tests are about the theta gate, but expiry-week positions are also
    force-closed after 15:15 IST — without pinning, they would pass or fail
    depending on what time of day the suite runs. The date is left as today so
    the DTE arithmetic in `_trade` still holds.
    """
    from datetime import time
    from zoneinfo import ZoneInfo
    ist = ZoneInfo("Asia/Kolkata")
    pinned = datetime.combine(datetime.now(ist).date(), time(11, 0), tzinfo=ist)
    monkeypatch.setattr(helpers, "_now_ist", lambda: pinned)


def _trade(db, *, premium, theta, dte, stop=1.0, target=9999.0):
    """An option whose theta/premium is far above the threshold, `dte` days out.

    stop/target are deliberately unreachable so only the theta rule can fire.
    """
    t = PaperTrade(
        trade_id="t1", call_id="c1", ticker="NIFTY-24500-PE", direction="BUY",
        status="open", asset_class="option", entry_price=premium,
        quantity=100.0, notional_inr=premium * 100, opened_at=datetime.utcnow(),
        stop_loss=stop, target_price=target,
        option_underlying="NIFTY", option_type="PE", option_strike=24500.0,
        option_expiry=date.today() + timedelta(days=dte),
        current_theta=theta, current_delta=-0.43,
        current_underlying_spot=24529.3,
    )
    db.add(t); db.commit()
    return t


def test_expiry_eve_burn_does_not_trigger_theta_exit(in_memory_db, monkeypatch):
    """The exact 08-10 case: 1 DTE, 49%/day burn. Must NOT close on theta."""
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=71.25, theta=-35.21, dte=1)

    evaluate_exit_option(in_memory_db, t, current_premium=66.55)

    assert t.status != "closed_theta"


def test_two_dte_is_still_gated(in_memory_db, monkeypatch):
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=97.90, theta=-41.96, dte=2)

    evaluate_exit_option(in_memory_db, t, current_premium=93.75)

    assert t.status != "closed_theta"


def test_theta_exit_still_fires_beyond_the_gate(in_memory_db, monkeypatch):
    """4 DTE with a genuine 30% burn — decay is still avoidable, so exit."""
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=100.0, theta=-30.0, dte=4)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.0)

    assert closed is True
    assert t.status == "closed_theta"


def test_gate_boundary_is_inclusive_at_min_dte(in_memory_db, monkeypatch):
    """Exactly THETA_EXIT_MIN_DTE days out still counts as enough time."""
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=100.0, theta=-30.0, dte=3)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.0)

    assert closed is True
    assert t.status == "closed_theta"


def test_gated_position_is_still_marked_to_market(in_memory_db, monkeypatch):
    """Skipping the theta rule must not skip the MTM update.

    Uses 2 DTE: at 1 DTE the expiry-day-minus-1 rule closes the trade, which
    nulls unrealized P&L and would mask whether MTM ran.
    """
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=71.25, theta=-35.21, dte=2)

    evaluate_exit_option(in_memory_db, t, current_premium=66.55)

    assert t.current_price == pytest.approx(66.55)
    assert t.unrealized_pnl_inr == pytest.approx((66.55 - 71.25) * 100.0)


def test_missing_expiry_does_not_gate_the_rule(in_memory_db, monkeypatch):
    """No expiry date means no DTE to test; fall back to the ratio alone."""
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 3)
    t = _trade(in_memory_db, premium=100.0, theta=-30.0, dte=4)
    t.option_expiry = None
    in_memory_db.commit()

    closed = evaluate_exit_option(in_memory_db, t, current_premium=100.0)

    assert closed is True
    assert t.status == "closed_theta"


def test_gate_can_be_disabled_with_zero(in_memory_db, monkeypatch):
    """MIN_DTE=0 restores the ungated behaviour for anyone who wants it."""
    monkeypatch.setattr(helpers, "THETA_EXIT_MIN_DTE", 0)
    t = _trade(in_memory_db, premium=71.25, theta=-35.21, dte=1)

    closed = evaluate_exit_option(in_memory_db, t, current_premium=66.55)

    assert closed is True
    assert t.status == "closed_theta"
