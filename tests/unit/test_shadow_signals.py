"""Tests for shadow-signal logging, outcome replay, and summary."""
from datetime import datetime, timedelta

import pytest

import src.analysis.shadow_signals as shadow
from src.data.database import ShadowSignal
from src.analysis.shadow_signals import (
    record_shadow, resolve_outcome, resolve_pending_shadows, shadow_summary,
)


# ---- resolve_outcome (pure) --------------------------------------------------

def test_resolve_buy_win_target_before_stop():
    # entry 100, stop 95, target 110; day2 high reaches target
    candles = [(108, 102, 105), (112, 106, 111)]
    status, ret = resolve_outcome("BUY", 100, 95, 110, candles)
    assert status == "win" and ret == pytest.approx(10.0)  # (110-100)/100*100


def test_resolve_buy_loss_stop_hit():
    candles = [(103, 94, 96)]  # low 94 <= stop 95
    status, ret = resolve_outcome("BUY", 100, 95, 110, candles)
    assert status == "loss" and ret == pytest.approx(-5.0)


def test_resolve_sell_win():
    # SELL entry 100, stop 105, target 90; low reaches target, stop untouched
    candles = [(102, 88, 91)]
    status, ret = resolve_outcome("SELL", 100, 105, 90, candles)
    assert status == "win" and ret == pytest.approx(10.0)  # (100-90)/100*100


def test_resolve_expired_uses_last_close():
    candles = [(105, 98, 103), (108, 101, 107)]  # neither level hit
    status, ret = resolve_outcome("BUY", 100, 90, 120, candles)
    assert status == "expired" and ret == pytest.approx(7.0)  # (107-100)/100*100


def test_resolve_unresolved_without_candles():
    assert resolve_outcome("BUY", 100, 90, 110, []) == ("unresolved", None)


def test_resolve_same_day_both_hit_assumes_stop_first():
    candles = [(111, 94, 100)]  # high>=target AND low<=stop same day
    status, _ = resolve_outcome("BUY", 100, 95, 110, candles)
    assert status == "loss"


# ---- record / resolve / summary (DB) -----------------------------------------

def test_record_shadow_persists(in_memory_db, monkeypatch):
    monkeypatch.setattr(shadow, "SHADOW_LOGGING_ENABLED", True)
    record_shadow(in_memory_db, call_id="c1", ticker="X.NS", direction="BUY",
                  skip_reason="tier", price=100.0, stop=95.0, target=110.0,
                  conflict_bucket="News-only", conviction=0.6, horizon_days=5)
    rows = in_memory_db.query(ShadowSignal).all()
    assert len(rows) == 1 and rows[0].skip_reason == "tier"


def test_record_shadow_noop_when_disabled(in_memory_db, monkeypatch):
    monkeypatch.setattr(shadow, "SHADOW_LOGGING_ENABLED", False)
    assert record_shadow(in_memory_db, call_id="c1", ticker="X.NS",
                         direction="BUY", skip_reason="tier", price=100.0,
                         stop=95.0, target=110.0) is None
    assert in_memory_db.query(ShadowSignal).count() == 0


def test_resolve_pending_only_ripe_signals(in_memory_db, monkeypatch):
    monkeypatch.setattr(shadow, "SHADOW_LOGGING_ENABLED", True)
    db = in_memory_db
    # ripe: created 10 days ago, horizon 5
    db.add(ShadowSignal(ticker="RIPE.NS", direction="BUY", skip_reason="tier",
                        price_at_signal=100.0, stop_loss=95.0, target_price=110.0,
                        horizon_days=5, status="pending",
                        created_at=datetime.utcnow() - timedelta(days=10)))
    # young: created today, horizon 5 -> not ripe
    db.add(ShadowSignal(ticker="YOUNG.NS", direction="BUY", skip_reason="tier",
                        price_at_signal=100.0, stop_loss=95.0, target_price=110.0,
                        horizon_days=5, status="pending",
                        created_at=datetime.utcnow()))
    db.commit()

    n = resolve_pending_shadows(
        db, fetch_candles=lambda t, s, e: [(112, 106, 111)],  # winning candle
    )
    assert n == 1
    ripe = db.query(ShadowSignal).filter_by(ticker="RIPE.NS").one()
    assert ripe.status == "win" and ripe.hypothetical_return_pct == pytest.approx(10.0)
    young = db.query(ShadowSignal).filter_by(ticker="YOUNG.NS").one()
    assert young.status == "pending"


def test_shadow_summary_aggregates_by_reason(in_memory_db):
    db = in_memory_db
    db.add(ShadowSignal(ticker="A", direction="BUY", skip_reason="tier",
                        price_at_signal=100.0, status="win",
                        hypothetical_return_pct=10.0, created_at=datetime.utcnow()))
    db.add(ShadowSignal(ticker="B", direction="BUY", skip_reason="tier",
                        price_at_signal=100.0, status="loss",
                        hypothetical_return_pct=-5.0, created_at=datetime.utcnow()))
    db.add(ShadowSignal(ticker="C", direction="BUY", skip_reason="regime",
                        price_at_signal=100.0, status="win",
                        hypothetical_return_pct=8.0, created_at=datetime.utcnow()))
    db.commit()

    s = shadow_summary(db)
    assert s["n"] == 3
    assert s["win_rate"] == pytest.approx(2 / 3 * 100)
    assert s["by_reason"]["tier"]["n"] == 2
    assert s["by_reason"]["tier"]["win_rate"] == 50.0
    assert s["by_reason"]["regime"]["win_rate"] == 100.0

