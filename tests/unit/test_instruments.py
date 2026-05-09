"""Tests for the equity ticker -> instrument_key resolver."""
from unittest.mock import patch

from src.broker import instruments


_FAKE_INSTRUMENTS = [
    {"segment": "NSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "NSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_EQ", "tradingsymbol": "TCS",
     "instrument_key": "NSE_EQ|INE467B01029", "name": "Tata Consultancy"},
    {"segment": "BSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "BSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_INDEX", "tradingsymbol": "NIFTY 50",
     "instrument_key": "NSE_INDEX|Nifty 50"},
]


def setup_function(_):
    instruments._reset_cache_for_tests()


def test_resolve_strips_ns_suffix_and_finds_nse_equity():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("RELIANCE.NS")
        assert key == "NSE_EQ|INE002A01018"


def test_resolve_strips_bo_suffix_and_finds_bse_equity():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("RELIANCE.BO")
        assert key == "BSE_EQ|INE002A01018"


def test_resolve_unknown_ticker_returns_none():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.equity_instrument_key("DOESNOTEXIST.NS")
        assert key is None


def test_resolve_caches_by_day(monkeypatch):
    calls = {"n": 0}

    def fake_fetch():
        calls["n"] += 1
        return _FAKE_INSTRUMENTS

    monkeypatch.setattr(instruments, "_fetch_instruments", fake_fetch)
    instruments.equity_instrument_key("TCS.NS")
    instruments.equity_instrument_key("RELIANCE.NS")
    instruments.equity_instrument_key("TCS.NS")
    assert calls["n"] == 1


def test_resolve_returns_none_when_fetch_fails(monkeypatch):
    monkeypatch.setattr(instruments, "_fetch_instruments", lambda: None)
    key = instruments.equity_instrument_key("RELIANCE.NS")
    assert key is None


def test_resolve_skips_non_equity_segments():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        # NSE_INDEX entry should NOT be returned as an equity key
        key = instruments.equity_instrument_key("NIFTY")
        assert key is None
