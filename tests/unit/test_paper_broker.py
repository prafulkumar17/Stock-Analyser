"""Tests for paper_broker — open/close param builders + mirror wrappers."""
from datetime import date
from unittest.mock import patch

import pytest

from src.broker import paper_broker
from src.data.database import PaperTrade


def _equity_trade(ticker="RELIANCE.NS", direction="BUY", quantity=10):
    return PaperTrade(
        trade_id=1, call_id="c1", ticker=ticker,
        direction=direction, asset_class="equity",
        quantity=quantity, entry_price=2500.0, notional_inr=25000.0,
        status="open",
    )


def _option_trade(
    underlying="NIFTY", strike=25000, option_type="CE",
    expiry=None, lots=1, lot_size=50, direction="BUY",
):
    return PaperTrade(
        trade_id=2, call_id="c2", ticker=f"{underlying}-{strike}-{option_type}",
        direction=direction, asset_class="option",
        option_underlying=underlying, option_strike=strike,
        option_type=option_type, option_expiry=expiry or date(2026, 5, 28),
        option_lots=lots, option_lot_size=lot_size,
        quantity=lots * lot_size, entry_price=76.0,
        notional_inr=lots * lot_size * 76.0, status="open",
    )


def _mf_trade():
    return PaperTrade(
        trade_id=3, call_id="c3", ticker="0P0000XW9C.BO",
        direction="BUY", asset_class="mf", mf_scheme_code="100123",
        quantity=100, entry_price=120.0, notional_inr=12000.0, status="open",
    )


def _bare_commodity_trade():
    return PaperTrade(
        trade_id=4, call_id="c4", ticker="MCX_GOLD",
        direction="BUY", asset_class="equity",  # quirk: bare commodity stored as equity
        quantity=1, entry_price=72000.0, notional_inr=72000.0, status="open",
    )


def test_build_open_params_equity_resolves_instrument_key():
    trade = _equity_trade()
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_open_params(trade)
    assert p == {
        "instrument_key": "NSE_EQ|INE002A01018",
        "quantity": 10,
        "transaction_type": "BUY",
    }


def test_build_open_params_equity_returns_none_when_unresolved():
    trade = _equity_trade(ticker="OBSCURE.NS")
    with patch("src.broker.paper_broker.equity_instrument_key", return_value=None):
        assert paper_broker._build_open_params(trade) is None


def test_build_open_params_option_resolves_via_chain():
    trade = _option_trade()
    with patch("src.broker.paper_broker.option_instrument_key",
               return_value="NSE_FO|54321"):
        p = paper_broker._build_open_params(trade)
    assert p == {
        "instrument_key": "NSE_FO|54321",
        "quantity": 50,
        "transaction_type": "BUY",
    }


def test_build_open_params_option_returns_none_when_unresolved():
    trade = _option_trade()
    with patch("src.broker.paper_broker.option_instrument_key", return_value=None):
        assert paper_broker._build_open_params(trade) is None


def test_build_open_params_skips_mf():
    assert paper_broker._build_open_params(_mf_trade()) is None


def test_build_open_params_skips_bare_commodity():
    assert paper_broker._build_open_params(_bare_commodity_trade()) is None


def test_build_close_params_flips_direction():
    trade = _equity_trade(direction="BUY")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_close_params(trade)
    assert p["transaction_type"] == "SELL"  # opposite of BUY
    assert p["quantity"] == 10
    assert p["instrument_key"] == "NSE_EQ|INE002A01018"


def test_build_close_params_sell_becomes_buy():
    trade = _equity_trade(direction="SELL")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_close_params(trade)
    assert p["transaction_type"] == "BUY"


def test_build_close_params_skips_mf():
    assert paper_broker._build_close_params(_mf_trade()) is None
