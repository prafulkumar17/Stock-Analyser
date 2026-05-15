"""Tests for paper_broker — open/close param builders + mirror wrappers."""
from datetime import date
from unittest.mock import patch

import pytest

from src.broker import paper_broker
from src.data.database import PaperTrade, SandboxOrder


def _equity_trade(ticker="RELIANCE.NS", direction="BUY", quantity=10):
    return PaperTrade(
        trade_id="t-eq-1", call_id="c1", ticker=ticker,
        direction=direction, asset_class="equity",
        quantity=quantity, entry_price=2500.0, notional_inr=25000.0,
        status="open",
    )


def _option_trade(
    underlying="NIFTY", strike=25000, option_type="CE",
    expiry=None, lots=1, lot_size=50, direction="BUY",
):
    return PaperTrade(
        trade_id="t-opt-2", call_id="c2", ticker=f"{underlying}-{strike}-{option_type}",
        direction=direction, asset_class="option",
        option_underlying=underlying, option_strike=strike,
        option_type=option_type, option_expiry=expiry or date(2026, 5, 28),
        option_lots=lots, option_lot_size=lot_size,
        quantity=lots * lot_size, entry_price=76.0,
        notional_inr=lots * lot_size * 76.0, status="open",
    )


def _mf_trade():
    return PaperTrade(
        trade_id="t-mf-3", call_id="c3", ticker="0P0000XW9C.BO",
        direction="BUY", asset_class="mf", mf_scheme_code="100123",
        quantity=100, entry_price=120.0, notional_inr=12000.0, status="open",
    )


def _bare_commodity_trade():
    return PaperTrade(
        trade_id="t-com-4", call_id="c4", ticker="MCX_GOLD",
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


def test_build_open_params_translates_reverse_to_sell():
    """The brain emits 'REVERSE' meaning 'flip the prior thesis'; ledger PnL
    treats REVERSE as SELL. Upstox only accepts BUY/SELL — sending REVERSE
    returns UDAPI1057. The mirror must map REVERSE -> SELL."""
    trade = _equity_trade(direction="REVERSE")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_open_params(trade)
    assert p["transaction_type"] == "SELL"


def test_build_close_params_flips_reverse_via_sell_translation():
    """Closing a REVERSE-direction trade goes REVERSE -> SELL (open mapping),
    then _flip(SELL) -> BUY, which is the correct order to close a short."""
    trade = _equity_trade(direction="REVERSE")
    with patch("src.broker.paper_broker.equity_instrument_key",
               return_value="NSE_EQ|INE002A01018"):
        p = paper_broker._build_close_params(trade)
    assert p["transaction_type"] == "BUY"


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


def test_mirror_open_no_op_when_disabled(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "0")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    called = {"n": 0}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: called.__setitem__("n", called["n"] + 1) or {})

    paper_broker.mirror_open(_equity_trade())

    assert called["n"] == 0
    assert in_memory_db.query(SandboxOrder).count() == 0


def test_mirror_open_skips_mf_silently(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    called = {"n": 0}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: called.__setitem__("n", called["n"] + 1) or {})

    paper_broker.mirror_open(_mf_trade())

    assert called["n"] == 0
    assert in_memory_db.query(SandboxOrder).count() == 0


def test_mirror_open_records_sent_on_success(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: {"data": {"order_id": "abc"}})

    trade = _equity_trade()
    paper_broker.mirror_open(trade)

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "sent"
    assert rows[0].action == "open"
    assert rows[0].upstox_order_id == "abc"
    assert rows[0].instrument_key == "NSE_EQ|INE002A01018"
    assert rows[0].quantity == 10
    assert rows[0].transaction_type == "BUY"


def test_mirror_open_records_error_on_none_response(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        lambda **kw: None)

    paper_broker.mirror_open(_equity_trade())

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "error"
    assert rows[0].upstox_order_id is None
    assert rows[0].error_msg is not None
    assert "place_order returned None" in rows[0].error_msg


def test_mirror_open_records_error_on_exception(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")

    def raising(**kw):
        raise RuntimeError("boom")
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        raising)

    # Must NOT raise
    paper_broker.mirror_open(_equity_trade())

    rows = in_memory_db.query(SandboxOrder).all()
    assert len(rows) == 1
    assert rows[0].status == "error"
    assert "boom" in (rows[0].error_msg or "")


def test_mirror_close_uses_opposite_transaction_type(in_memory_db, monkeypatch):
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.SessionLocal",
                        lambda: in_memory_db)
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")
    captured = {}
    def fake_place(**kw):
        captured.update(kw)
        return {"data": {"order_id": "xyz"}}
    monkeypatch.setattr("src.broker.paper_broker.upstox_client.place_order",
                        fake_place)

    trade = _equity_trade(direction="BUY")
    paper_broker.mirror_close(trade, exit_reason="target_hit")

    assert captured["transaction_type"] == "SELL"
    rows = in_memory_db.query(SandboxOrder).all()
    assert rows[0].action == "close"
    assert rows[0].transaction_type == "SELL"
    assert rows[0].status == "sent"


def test_mirror_open_swallows_session_local_failure(monkeypatch):
    """Even if SessionLocal() itself raises, mirror_open must NOT propagate."""
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")

    def boom():
        raise RuntimeError("DB pool exhausted")

    monkeypatch.setattr("src.broker.paper_broker.SessionLocal", boom)

    # Must NOT raise
    paper_broker.mirror_open(_equity_trade())


def test_mirror_close_swallows_session_local_failure(monkeypatch):
    """Same guarantee for mirror_close."""
    monkeypatch.setenv("BROKER_MIRROR_ENABLED", "1")
    monkeypatch.setattr("src.broker.paper_broker.equity_instrument_key",
                        lambda t: "NSE_EQ|INE002A01018")

    def boom():
        raise RuntimeError("DB pool exhausted")

    monkeypatch.setattr("src.broker.paper_broker.SessionLocal", boom)

    # Must NOT raise
    paper_broker.mirror_close(_equity_trade(), exit_reason="x")
