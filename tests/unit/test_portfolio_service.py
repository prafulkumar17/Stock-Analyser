"""Tests for src.portfolio.service — xlsx → DTO normalisation."""
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from src.portfolio.service import (
    load_closed_trades,
    load_equity_curve,
    load_holdings_snapshot,
)


def _write_fixture_xlsx(path: Path) -> None:
    """Build a tiny but representative ledger workbook for service tests."""
    wb = Workbook()
    wb.remove(wb.active)

    # Open Positions: 1 equity (BUY profit), 1 MCX commodity (REVERSE loss)
    ws = wb.create_sheet("Open Positions")
    ws.append([
        "trade_id", "call_id", "ticker", "direction", "asset_class", "sector",
        "tier", "conflict", "generated_by", "opened_at",
        "entry_price", "quantity", "notional_inr",
        "stop_loss", "target_price", "time_horizon_days", "expires_at",
        "current_price", "unrealized_pnl_inr", "unrealized_pnl_pct", "days_open",
    ])
    ws.append([
        "t1", "c1", "RELIANCE.NS", "BUY", "equity", "Energy",
        1, "Confirmed", "scheduled", datetime(2026, 5, 14, 10, 0, 0),
        2900.0, 3.448, 10000.0,
        2800.0, 3000.0, 5, datetime(2026, 5, 19),
        2930.0, 103.45, 0.01034, 1,
    ])
    ws.append([
        "t2", "c2", "MCX_GOLD", "REVERSE", "equity", "Commodities",
        1, "News-only", "news_event", datetime(2026, 5, 15, 16, 0, 0),
        159000.0, 0.0629, 10000.0,
        None, None, 5, datetime(2026, 5, 20),
        158450.0, 34.58, 0.00346, 0,
    ])

    # Options: 1 open (loss), 1 closed (target hit)
    opt = wb.create_sheet("Options")
    opt.append([
        "trade_id", "straddle_id", "underlying", "strike", "expiry", "option_type",
        "direction", "source", "sector", "picked_at",
        "entry_premium", "current_premium", "lot_size", "lots", "notional_inr",
        "status", "days_to_expiry", "days_held", "pnl_pct", "pnl_inr",
        "exit_premium", "exit_reason", "stop_loss", "target_price",
    ])
    opt.append([
        "o1", None, "NIFTY", 23750, datetime(2026, 5, 19), "PE",
        "BUY", "translation", "IT", datetime(2026, 5, 15, 9, 40, 0),
        180.0, 200.0, 50, 1, 9000.0,
        "open", 4, 0, 0.111, 1000.0,
        None, None, 90.0, 360.0,
    ])
    opt.append([
        "o2", None, "NIFTY", 23850, datetime(2026, 5, 19), "CE",
        "BUY", "translation", "Energy", datetime(2026, 5, 14, 10, 0, 0),
        100.0, 150.0, 50, 1, 5000.0,
        "closed_target", 5, 1, 0.5, 2500.0,
        150.0, "closed_target", 50.0, 200.0,
    ])

    # Closed Positions: 1 winning equity, 1 losing equity
    cp = wb.create_sheet("Closed Positions")
    cp.append([
        "trade_id", "call_id", "ticker", "direction", "asset_class", "sector",
        "tier", "conflict", "generated_by", "opened_at",
        "entry_price", "quantity", "notional_inr",
        "stop_loss", "target_price", "time_horizon_days", "expires_at",
        "current_price", "unrealized_pnl_inr", "unrealized_pnl_pct",
        "closed_at", "exit_price", "exit_reason",
        "realized_pnl_inr", "realized_pnl_pct", "holding_days",
    ])
    cp.append([
        "t10", "c10", "TCS.NS", "BUY", "equity", "IT", 1, "Confirmed", "scheduled",
        datetime(2026, 5, 13, 10, 0, 0),
        3500.0, 2.857, 10000.0, 3450.0, 3600.0, 5, datetime(2026, 5, 18),
        3600.0, 285.71, 0.02857,
        datetime(2026, 5, 14, 14, 30, 0), 3600.0, "closed_target",
        285.71, 0.02857, 1,
    ])
    cp.append([
        "t11", "c11", "WIPRO.NS", "BUY", "equity", "IT", 2, "News-only", "news_event",
        datetime(2026, 5, 13, 11, 0, 0),
        500.0, 20.0, 10000.0, 490.0, 520.0, 5, datetime(2026, 5, 18),
        490.0, -200.0, -0.02,
        datetime(2026, 5, 14, 15, 0, 0), 490.0, "closed_stop",
        -200.0, -0.02, 1,
    ])
    # Closed Positions also receives a shadow row for each closed option,
    # mirroring how the ledger writer behaves in production.
    cp.append([
        "to1", "co1", "NIFTY-23850-CE-2026-05-19", "BUY", "option", "Energy",
        1, "Confirmed", "translation", datetime(2026, 5, 14, 10, 0, 0),
        100.0, 50.0, 5000.0, None, None, 5, datetime(2026, 5, 19),
        150.0, 2500.0, 0.5,
        datetime(2026, 5, 14, 14, 0, 0), 150.0, "closed_target",
        2500.0, 0.5, 1,
    ])

    # Daily Equity Curve: 3 days
    eq = wb.create_sheet("Daily Equity Curve")
    eq.append([
        "date", "realized_pnl_today", "unrealized_pnl_total", "cash_inr",
        "open_positions_mtm", "portfolio_equity",
        "pct_return_today", "cumulative_return", "drawdown_from_peak",
    ])
    eq.append([datetime(2026, 5, 13), 0.0, 0.0, 10000000.0, 0.0, 10000000.0, 0.0, 0.0, 0.0])
    eq.append([datetime(2026, 5, 14), 85.71, -100.0, 9990000.0, 9900.0, 9999800.0, -0.00002, -0.00002, -0.00002])
    eq.append([datetime(2026, 5, 15), -200.0, -50.0, 9989000.0, 19950.0, 10008950.0, 0.0009, 0.000895, 0.0])

    wb.save(path)


@pytest.fixture
def ledger_path(tmp_path: Path) -> str:
    p = tmp_path / "ledger_test.xlsx"
    _write_fixture_xlsx(p)
    return str(p)


# --------------------------------------------------------------------------- #
# load_holdings_snapshot
# --------------------------------------------------------------------------- #

def test_holdings_returns_none_when_path_missing(tmp_path: Path):
    snap = load_holdings_snapshot(str(tmp_path / "does_not_exist.xlsx"))
    assert snap is None


def test_holdings_normalises_all_three_asset_classes(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    by_class = {h.asset_class: h for h in snap.holdings}
    assert set(by_class) == {"equity", "commodity", "option"}, by_class.keys()


def test_mcx_ticker_routes_to_commodity_not_equity(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    gold = next(h for h in snap.holdings if h.instrument == "MCX_GOLD")
    assert gold.asset_class == "commodity"


def test_option_instrument_label_combines_underlying_strike_type(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    opt = next(h for h in snap.holdings if h.asset_class == "option")
    assert opt.instrument == "NIFTY 23750 PE"
    assert opt.instrument_sub is not None
    assert "Exp 2026-05-19" in opt.instrument_sub
    assert "DTE 4" in opt.instrument_sub


def test_option_quantity_is_lot_size_times_lots(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    opt = next(h for h in snap.holdings if h.asset_class == "option")
    assert opt.quantity == 50.0


def test_closed_options_excluded_from_holdings(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    opts = [h for h in snap.holdings if h.asset_class == "option"]
    assert len(opts) == 1
    assert opts[0].trade_id == "o1"


def test_equity_holding_carries_stop_and_target(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    eq = next(h for h in snap.holdings if h.instrument == "RELIANCE.NS")
    assert eq.stop_loss == pytest.approx(2800.0)
    assert eq.target_price == pytest.approx(3000.0)


def test_commodity_holding_missing_levels_stay_none(ledger_path: str):
    """MCX_GOLD row has blank stop/target — must surface as None, not 0.0."""
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    gold = next(h for h in snap.holdings if h.instrument == "MCX_GOLD")
    assert gold.stop_loss is None
    assert gold.target_price is None


def test_option_holding_carries_premium_stop_and_target(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    opt = next(h for h in snap.holdings if h.asset_class == "option")
    assert opt.stop_loss == pytest.approx(90.0)
    assert opt.target_price == pytest.approx(360.0)


def test_summary_invested_is_sum_of_holdings(ledger_path: str):
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    # 10000 equity + 10000 commodity + 9000 option
    assert snap.summary.invested_inr == pytest.approx(29_000.0, rel=0.001)
    assert snap.summary.n_open == 3


def test_summary_today_pnl_is_realized_plus_unrealized_delta(ledger_path: str):
    """today_pnl = realized_today + (unrealized_today - unrealized_yesterday)."""
    snap = load_holdings_snapshot(ledger_path)
    assert snap is not None
    # last row: realized=-200, unrealized=-50; prev row: unrealized=-100
    # delta = -50 - (-100) = +50; today = -200 + 50 = -150
    assert snap.summary.today_pnl_inr == pytest.approx(-150.0, rel=1e-3)


def test_summary_shows_starting_capital_when_no_equity_history(
    tmp_path: Path, monkeypatch
):
    """A funded-but-idle portfolio (no trades, empty equity curve) reports its
    starting capital as cash/equity, not ₹0."""
    monkeypatch.setattr("src.notifier.ledger.STARTING_CAPITAL_INR", 1_000_000.0)
    wb = Workbook()
    wb.remove(wb.active)
    wb.create_sheet("Open Positions").append([
        "trade_id", "ticker", "direction", "entry_price", "quantity",
        "notional_inr", "current_price", "unrealized_pnl_inr",
        "unrealized_pnl_pct", "days_open",
    ])
    wb.create_sheet("Daily Equity Curve").append([
        "date", "realized_pnl_today", "unrealized_pnl_total", "cash_inr",
        "open_positions_mtm", "portfolio_equity",
        "pct_return_today", "cumulative_return", "drawdown_from_peak",
    ])
    p = tmp_path / "fresh.xlsx"
    wb.save(p)

    snap = load_holdings_snapshot(str(p))
    assert snap is not None
    assert snap.summary.n_open == 0
    assert snap.summary.cash_inr == pytest.approx(1_000_000.0)
    assert snap.summary.portfolio_equity_inr == pytest.approx(1_000_000.0)


def test_holdings_handles_missing_optional_columns(tmp_path: Path):
    """Service must not raise if a sheet lacks an optional column."""
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("Open Positions")
    ws.append(["trade_id", "ticker", "direction", "entry_price", "quantity",
               "notional_inr", "current_price", "unrealized_pnl_inr",
               "unrealized_pnl_pct", "days_open"])
    ws.append(["t1", "INFY.NS", "BUY", 1500.0, 6.66, 10000.0,
               1510.0, 66.6, 0.0066, 0])
    wb.create_sheet("Daily Equity Curve").append([
        "date", "realized_pnl_today", "unrealized_pnl_total", "cash_inr",
        "open_positions_mtm", "portfolio_equity",
        "pct_return_today", "cumulative_return", "drawdown_from_peak",
    ])
    p = tmp_path / "minimal.xlsx"
    wb.save(p)

    snap = load_holdings_snapshot(str(p))
    assert snap is not None
    assert len(snap.holdings) == 1
    assert snap.holdings[0].sector is None
    assert snap.holdings[0].tier is None


# --------------------------------------------------------------------------- #
# load_closed_trades
# --------------------------------------------------------------------------- #

def test_closed_trades_returns_none_when_path_missing(tmp_path: Path):
    assert load_closed_trades(str(tmp_path / "missing.xlsx")) is None


def test_closed_trades_aggregates_wins_losses_total(ledger_path: str):
    payload = load_closed_trades(ledger_path)
    assert payload is not None
    # TCS +285.71, WIPRO -200, NIFTY 23850 CE option +2500
    assert payload.wins == 2
    assert payload.losses == 1
    assert payload.total_realized_inr == pytest.approx(285.71 - 200.0 + 2500.0, rel=1e-3)


def test_closed_trades_sorted_newest_first(ledger_path: str):
    payload = load_closed_trades(ledger_path)
    assert payload is not None
    times = [t.closed_at for t in payload.trades if t.closed_at]
    assert times == sorted(times, reverse=True)


def test_closed_options_classified_as_option(ledger_path: str):
    payload = load_closed_trades(ledger_path)
    assert payload is not None
    opt_trade = next(t for t in payload.trades if t.instrument.startswith("NIFTY"))
    assert opt_trade.asset_class == "option"


# --------------------------------------------------------------------------- #
# load_equity_curve
# --------------------------------------------------------------------------- #

def test_equity_curve_returns_oldest_to_newest(ledger_path: str):
    payload = load_equity_curve(days=14, path=ledger_path)
    assert payload is not None
    dates = [r.date for r in payload.rows]
    assert dates == sorted(dates)


def test_equity_curve_respects_days_limit(ledger_path: str):
    payload = load_equity_curve(days=2, path=ledger_path)
    assert payload is not None
    assert len(payload.rows) == 2
    # last two days of the fixture
    assert payload.rows[-1].portfolio_equity == pytest.approx(10008950.0)


def test_equity_curve_returns_none_when_path_missing(tmp_path: Path):
    assert load_equity_curve(path=str(tmp_path / "nope.xlsx")) is None
