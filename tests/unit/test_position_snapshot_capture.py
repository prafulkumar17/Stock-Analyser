"""
Daily indicator capture for open positions.

Written from inside mark_to_market rather than a scheduled job: the host
machine is off for much of market hours, which is why thesis_reeval (cron
15:45 IST) has run 6 times in the system's life. A capture that rides the
5-minute job runs whenever anything runs at all.
"""
import math
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

import src.analysis.position_snapshot as snap_mod
from src.analysis.position_snapshot import capture_snapshot
from src.data.database import PaperTrade, PositionSnapshot
from src.notifier.jobs import mark_to_market_job


@pytest.fixture(autouse=True)
def _clear_ohlc_cache():
    snap_mod._OHLC_CACHE.clear()
    yield
    snap_mod._OHLC_CACHE.clear()


@pytest.fixture
def _fake_ohlc(monkeypatch):
    """60 rows of synthetic OHLCV — enough for the 50-row indicator minimum.

    The series trends up but with genuine pullbacks. A strictly monotonic
    series would have zero down-days, making RSI's gain/loss ratio infinite
    and the indicator NaN — so the fixture must oscillate or the technicals
    it is meant to exercise never compute.
    """
    def _fetch(ticker, period="6mo"):
        n = 60
        closes = [100.0 + i * 0.1 + 1.5 * math.sin(i / 2.0) for i in range(n)]
        return pd.DataFrame({
            "date": pd.date_range("2026-06-01", periods=n),
            "open": [c - 0.2 for c in closes],
            "high": [c + 0.8 for c in closes],
            "low": [c - 0.8 for c in closes],
            "close": closes,
            "volume": [10000 + i * 10 for i in range(n)],
        })
    monkeypatch.setattr(snap_mod, "get_historical_prices", _fetch)


def _trade(db, *, trade_id="t1", ticker="TEST.NS", days_ago=2):
    t = PaperTrade(
        trade_id=trade_id, call_id=f"c-{trade_id}", ticker=ticker,
        direction="BUY", status="open", asset_class="equity",
        entry_price=100.0, quantity=100.0, notional_inr=10000.0,
        opened_at=datetime.utcnow() - timedelta(days=days_ago),
        unrealized_pnl_inr=250.0, mfe_inr=300.0, mae_inr=-40.0,
    )
    db.add(t); db.commit()
    return t


def test_capture_writes_one_row(in_memory_db, _fake_ohlc):
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.trade_id == "t1"
    assert row.snapshot_date == date.today()
    assert row.rsi is not None
    # Pin the derived values, not just their presence: these two columns are
    # computed here rather than read from the indicator dict, so a formula
    # bug would still produce a non-None number and pass a bare not-None check.
    assert row.sma_50_distance_pct == pytest.approx(-3.34)   # 100*(100.0-103.46)/103.46
    assert row.atr_pct == pytest.approx(1.6)                 # 100*1.6/100.0
    assert row.volume_trend is not None


def test_position_state_is_recorded(in_memory_db, _fake_ohlc):
    t = _trade(in_memory_db, days_ago=3)

    capture_snapshot(in_memory_db, t)

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.unrealized_pnl_inr == pytest.approx(250.0)
    assert row.mfe_inr == pytest.approx(300.0)
    assert row.days_open == 3


def test_second_call_same_day_is_a_no_op(in_memory_db, _fake_ohlc):
    """mark_to_market runs every 5 minutes; capture is once per day per trade."""
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True
    assert capture_snapshot(in_memory_db, t) is False
    assert in_memory_db.query(PositionSnapshot).count() == 1


def test_ohlc_is_cached_per_ticker_per_day(in_memory_db, monkeypatch):
    """Two trades on one ticker must cost one fetch, mirroring options/atr.py."""
    calls = []

    def _fetch(ticker, period="6mo"):
        calls.append(ticker)
        n = 60
        return pd.DataFrame({
            "date": pd.date_range("2026-06-01", periods=n),
            "open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
            "close": [100.0 + i * 0.1 for i in range(n)], "volume": [10000] * n,
        })
    monkeypatch.setattr(snap_mod, "get_historical_prices", _fetch)

    t1 = _trade(in_memory_db, trade_id="t1")
    t2 = _trade(in_memory_db, trade_id="t2")
    capture_snapshot(in_memory_db, t1)
    capture_snapshot(in_memory_db, t2)

    assert calls == ["TEST.NS"]


def test_unpriceable_ticker_still_records_position_state(in_memory_db, monkeypatch):
    """Indicators are best-effort; the position's own numbers are not."""
    monkeypatch.setattr(snap_mod, "get_historical_prices",
                        lambda *a, **k: pd.DataFrame())
    t = _trade(in_memory_db, ticker="ILLIQUID.NS")

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.rsi is None
    assert row.unrealized_pnl_inr == pytest.approx(250.0)


def test_fetch_failure_never_propagates(in_memory_db, monkeypatch):
    """Capture is research instrumentation — it must never break marking."""
    def _boom(*a, **k):
        raise RuntimeError("yfinance down")
    monkeypatch.setattr(snap_mod, "get_historical_prices", _boom)
    t = _trade(in_memory_db)

    assert capture_snapshot(in_memory_db, t) is True

    row = in_memory_db.query(PositionSnapshot).one()
    assert row.rsi is None


def test_options_are_skipped(in_memory_db, _fake_ohlc):
    """Equity indicators don't describe an option leg."""
    t = _trade(in_memory_db)
    t.asset_class = "option"
    in_memory_db.commit()

    assert capture_snapshot(in_memory_db, t) is False
    assert in_memory_db.query(PositionSnapshot).count() == 0


def test_commit_failure_does_not_propagate(in_memory_db, _fake_ohlc, monkeypatch):
    """A failed write must not escape into the marking loop.

    mark_to_market shares one session across every open trade, so an
    un-rolled-back failure here would break every trade evaluated after it.
    """
    t = _trade(in_memory_db)
    monkeypatch.setattr(type(in_memory_db), "commit",
                        lambda self: (_ for _ in ()).throw(RuntimeError("db locked")))

    assert capture_snapshot(in_memory_db, t) is False


def test_rollback_failure_does_not_propagate(in_memory_db, _fake_ohlc, monkeypatch):
    """A dropped DBAPI connection can make db.rollback() itself raise.

    That must not escape either: mark_to_market shares one session across
    every open trade, and option trades return early from capture_snapshot
    before ever touching the DB, so they cannot heal a poisoned session —
    only the next equity trade's existence query would. If the rollback
    guard itself is missing, a double-fault here would propagate out of
    capture_snapshot and abort the whole marking loop.
    """
    t = _trade(in_memory_db)
    monkeypatch.setattr(type(in_memory_db), "commit",
                        lambda self: (_ for _ in ()).throw(RuntimeError("db locked")))
    monkeypatch.setattr(type(in_memory_db), "rollback",
                        lambda self: (_ for _ in ()).throw(RuntimeError("connection dropped")))

    assert capture_snapshot(in_memory_db, t) is False


def test_snapshot_captured_via_job_even_when_price_unavailable(
    in_memory_db, _fake_ohlc, monkeypatch, tmp_path,
):
    """The guarantee must hold through the real job, not just a direct call.

    mark_to_market's price-fetch skip used to `continue` before capture ever
    ran, silently dropping illiquid/halted tickers from the dataset — exactly
    the trades whose exit behaviour is most worth studying. Capture now runs
    before that skip; drive the actual job (not capture_snapshot directly) to
    prove the ordering in jobs.py, mirroring the SessionLocal/get_close_price
    monkeypatch pattern used in test_mark_to_market_job.py.
    """
    t = _trade(in_memory_db)

    monkeypatch.setattr("src.notifier.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.notifier.jobs.get_close_price", lambda ticker: None)
    monkeypatch.setattr("src.notifier.jobs.LEDGER_PATH", str(tmp_path / "l.xlsx"))

    mark_to_market_job()

    in_memory_db.refresh(t)
    assert t.status == "open"  # price unavailable -> not marked/closed
    row = in_memory_db.query(PositionSnapshot).filter_by(trade_id=t.trade_id).one()
    assert row.unrealized_pnl_inr == pytest.approx(250.0)
