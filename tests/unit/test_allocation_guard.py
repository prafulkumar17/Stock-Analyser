"""Tests for the per-asset-class allocation guard."""
import logging
from datetime import date
from uuid import uuid4

import pytest

from src.data.database import PaperTrade


def _add_trade(db, *, asset_class: str, notional: float, status: str = "open"):
    """Insert a minimal PaperTrade row for exposure tests."""
    db.add(PaperTrade(
        trade_id=uuid4().hex,
        call_id=uuid4().hex,
        ticker=f"X-{uuid4().hex[:6]}",
        direction="BUY",
        notional_inr=notional,
        entry_price=100.0,
        quantity=notional / 100.0,
        status=status,
        asset_class=asset_class,
    ))
    db.commit()


# --- current_exposure ---

def test_current_exposure_empty_db_returns_zeros(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    assert current_exposure(in_memory_db) == {
        "equity": 0.0, "mf": 0.0, "option": 0.0,
    }


def test_current_exposure_sums_open_trades_per_asset_class(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=10000)
    _add_trade(in_memory_db, asset_class="equity", notional=15000)
    _add_trade(in_memory_db, asset_class="mf", notional=10000)
    _add_trade(in_memory_db, asset_class="option", notional=2500)
    _add_trade(in_memory_db, asset_class="option", notional=5000)
    exposure = current_exposure(in_memory_db)
    assert exposure["equity"] == 25000.0
    assert exposure["mf"] == 10000.0
    assert exposure["option"] == 7500.0


def test_current_exposure_ignores_closed_trades(in_memory_db):
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=10000, status="open")
    _add_trade(in_memory_db, asset_class="equity", notional=999999, status="closed_target")
    _add_trade(in_memory_db, asset_class="equity", notional=999999, status="closed_stop")
    assert current_exposure(in_memory_db)["equity"] == 10000.0


def test_current_exposure_handles_unknown_asset_class_gracefully(in_memory_db):
    """A row with an unrecognized asset_class must not crash; just isn't returned."""
    from src.ledger.allocation_guard import current_exposure
    _add_trade(in_memory_db, asset_class="equity", notional=5000)
    _add_trade(in_memory_db, asset_class="currency", notional=999999)  # not in CAPS
    exposure = current_exposure(in_memory_db)
    assert exposure["equity"] == 5000.0
    assert exposure == {"equity": 5000.0, "mf": 0.0, "option": 0.0}


# --- can_open ---

def test_can_open_returns_true_when_well_under_cap(in_memory_db):
    from src.ledger.allocation_guard import can_open
    _add_trade(in_memory_db, asset_class="equity", notional=100000)  # ₹1L of ₹6L cap
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is True


def test_can_open_returns_false_when_would_exceed_cap(in_memory_db):
    from src.ledger.allocation_guard import can_open
    # Equity cap is 60% of ₹10L = ₹6L. Pre-fill ₹5.95L, try to add ₹10K.
    _add_trade(in_memory_db, asset_class="equity", notional=595000)
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is False


def test_can_open_returns_true_at_exact_boundary(in_memory_db):
    """exposure + notional == cap is allowed (the <= semantic)."""
    from src.ledger.allocation_guard import can_open
    # ₹5.99L + ₹10K = ₹6L exactly == cap
    _add_trade(in_memory_db, asset_class="equity", notional=590000)
    assert can_open(in_memory_db, asset_class="equity", notional=10000) is True


def test_can_open_returns_false_when_already_over_cap(in_memory_db):
    """Defensive: if cap was breached somehow (e.g., env reconfig), no new opens."""
    from src.ledger.allocation_guard import can_open
    _add_trade(in_memory_db, asset_class="equity", notional=700000)  # already over ₹6L
    assert can_open(in_memory_db, asset_class="equity", notional=1) is False


def test_can_open_unknown_asset_class_returns_false(in_memory_db, caplog):
    from src.ledger.allocation_guard import can_open
    with caplog.at_level(logging.WARNING):
        result = can_open(in_memory_db, asset_class="currency", notional=1000)
    assert result is False
    assert any("unknown asset_class" in r.message for r in caplog.records)


def test_check_caps_or_warn_emits_warning_on_misconfigured_pcts(caplog):
    from src.ledger.allocation_guard import _check_caps_or_warn
    with caplog.at_level(logging.WARNING):
        _check_caps_or_warn(equity_pct=0.7, mf_pct=0.4, option_pct=0.2)  # sums to 1.3
    assert any("misconfigured caps" in r.message for r in caplog.records)


def test_check_caps_or_warn_silent_when_well_formed(caplog):
    from src.ledger.allocation_guard import _check_caps_or_warn
    with caplog.at_level(logging.WARNING):
        _check_caps_or_warn(equity_pct=0.6, mf_pct=0.2, option_pct=0.2)  # sums to 1.0
    assert not any("misconfigured caps" in r.message for r in caplog.records)
