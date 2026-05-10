"""Tests for the equity ticker -> instrument_key resolver."""
from datetime import datetime, timedelta
from unittest.mock import patch

from src.broker import instruments


def _ms_from_now(days: int) -> int:
    return int((datetime.now() + timedelta(days=days)).timestamp() * 1000)


_FAKE_INSTRUMENTS = [
    {"segment": "NSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "NSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_EQ", "tradingsymbol": "TCS",
     "instrument_key": "NSE_EQ|INE467B01029", "name": "Tata Consultancy"},
    {"segment": "BSE_EQ", "tradingsymbol": "RELIANCE",
     "instrument_key": "BSE_EQ|INE002A01018", "name": "Reliance Industries"},
    {"segment": "NSE_INDEX", "tradingsymbol": "NIFTY 50",
     "instrument_key": "NSE_INDEX|Nifty 50"},
    # MCX FUT contracts: GOLD has three expiries (one expired, two future)
    {"segment": "MCX_FO", "instrument_type": "FUT", "asset_symbol": "GOLD",
     "instrument_key": "MCX_FO|GOLD-PAST", "expiry": _ms_from_now(-10)},
    {"segment": "MCX_FO", "instrument_type": "FUT", "asset_symbol": "GOLD",
     "instrument_key": "MCX_FO|GOLD-NEAR", "expiry": _ms_from_now(20)},
    {"segment": "MCX_FO", "instrument_type": "FUT", "asset_symbol": "GOLD",
     "instrument_key": "MCX_FO|GOLD-FAR",  "expiry": _ms_from_now(60)},
    # SILVER has a single active future
    {"segment": "MCX_FO", "instrument_type": "FUT", "asset_symbol": "SILVER",
     "instrument_key": "MCX_FO|SILVER-NEAR", "expiry": _ms_from_now(30)},
    # CRUDEOIL has only an expired future — should resolve to None
    {"segment": "MCX_FO", "instrument_type": "FUT", "asset_symbol": "CRUDEOIL",
     "instrument_key": "MCX_FO|CRUDEOIL-PAST", "expiry": _ms_from_now(-5)},
    # MCX option (CE) for GOLD — must be ignored (FUT only)
    {"segment": "MCX_FO", "instrument_type": "CE", "asset_symbol": "GOLD",
     "instrument_key": "MCX_FO|GOLD-CE-IGNORE", "expiry": _ms_from_now(30)},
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


# --- mcx_instrument_key ------------------------------------------------------


def test_mcx_resolves_to_nearest_active_future():
    """MCX_GOLD with an expired + near + far FUT picks the near-month one."""
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.mcx_instrument_key("MCX_GOLD")
    assert key == "MCX_FO|GOLD-NEAR"


def test_mcx_returns_none_when_all_futures_expired():
    """MCX_CRUDEOIL only has an expired FUT — no active contract to price."""
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.mcx_instrument_key("MCX_CRUDEOIL")
    assert key is None


def test_mcx_returns_none_for_unknown_underlying():
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.mcx_instrument_key("MCX_PALLADIUM")
    assert key is None


def test_mcx_ignores_options_picks_only_futures():
    """MCX_FO has both FUT and option (CE/PE) rows — resolver must filter to FUT only."""
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        key = instruments.mcx_instrument_key("MCX_GOLD")
    # Even though there's a CE row with closer expiry it must NOT be picked
    assert key != "MCX_FO|GOLD-CE-IGNORE"


def test_mcx_returns_none_when_fetch_fails(monkeypatch):
    monkeypatch.setattr(instruments, "_fetch_instruments", lambda: None)
    assert instruments.mcx_instrument_key("MCX_GOLD") is None


def test_mcx_returns_none_for_non_mcx_ticker():
    """Equity-shaped ticker should bail out cleanly, not match anything."""
    with patch.object(instruments, "_fetch_instruments", return_value=_FAKE_INSTRUMENTS):
        assert instruments.mcx_instrument_key("RELIANCE.NS") is None
