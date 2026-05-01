"""Tests for the continuous-contract MCX data stitcher."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

import pandas as pd
import pytest


IST = ZoneInfo("Asia/Kolkata")


def _bars(n: int, start_ts: datetime, base_close: float) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [start_ts + timedelta(days=i) for i in range(n)], tz=IST
    )
    closes = [base_close + i for i in range(n)]
    return pd.DataFrame({
        "open":   closes,
        "high":   [c + 0.5 for c in closes],
        "low":    [c - 0.5 for c in closes],
        "close":  closes,
        "volume": [1000] * n,
        "oi":     [5000] * n,
    }, index=idx)


def _cfg():
    return {
        "instrument_key_active": "MCX_FO|ACTIVE",
        "instrument_key_previous": "MCX_FO|PREV",
    }


def test_active_only_when_active_has_enough_bars():
    from src.services.mcx_data_service import get_continuous_mcx_history

    active = _bars(100, datetime(2026, 1, 1, tzinfo=IST), 70000.0)
    with patch("src.services.mcx_data_service.get_historical_candles") as fetch:
        fetch.return_value = active
        df = get_continuous_mcx_history("GOLD", _cfg(), days=90)

    assert len(df) == 90
    assert fetch.call_count == 1


def test_stitches_previous_contract_when_active_is_short():
    from src.services.mcx_data_service import get_continuous_mcx_history

    # 60 prev bars (close = 69941..70000) + 30 active bars = 90 total → tail(90) is all
    prev = _bars(60, datetime(2026, 1, 21, tzinfo=IST), 69941.0)
    active = _bars(30, datetime(2026, 4, 1, tzinfo=IST), 71000.0)

    def _fetch(instrument_key, **kwargs):
        return active if "ACTIVE" in instrument_key else prev

    with patch("src.services.mcx_data_service.get_historical_candles", side_effect=_fetch):
        df = get_continuous_mcx_history("GOLD", _cfg(), days=90)

    assert len(df) == 90
    prev_last_close = 70000.0  # last bar of prev (close = 69941 + 59 = 70000)
    active_first_open = 71000.0
    factor = active_first_open / prev_last_close
    expected_first_close = 69941.0 * factor
    assert abs(df["close"].iloc[0] - expected_first_close) < 0.01
    assert df["volume"].iloc[0] == 1000
    last_prev_close_adj = prev["close"].iloc[-1] * factor
    first_active_open = active["open"].iloc[0]
    gap_pct = abs(first_active_open - last_prev_close_adj) / last_prev_close_adj
    assert gap_pct < 0.01


def test_returns_active_only_when_previous_is_empty():
    from src.services.mcx_data_service import get_continuous_mcx_history

    active = _bars(30, datetime(2026, 4, 1, tzinfo=IST), 71000.0)

    def _fetch(instrument_key, **kwargs):
        return active if "ACTIVE" in instrument_key else pd.DataFrame()

    with patch("src.services.mcx_data_service.get_historical_candles", side_effect=_fetch):
        df = get_continuous_mcx_history("GOLD", _cfg(), days=90)

    assert len(df) == 30
    assert df["close"].iloc[-1] == active["close"].iloc[-1]


def test_returns_empty_when_both_contracts_empty(caplog):
    from src.services.mcx_data_service import get_continuous_mcx_history

    with patch("src.services.mcx_data_service.get_historical_candles") as fetch:
        fetch.return_value = pd.DataFrame()
        with caplog.at_level("WARNING"):
            df = get_continuous_mcx_history("GOLD", _cfg(), days=90)

    assert df.empty
    assert any("GOLD" in r.message for r in caplog.records)


def test_no_previous_key_in_config_skips_stitch():
    from src.services.mcx_data_service import get_continuous_mcx_history

    active = _bars(30, datetime(2026, 4, 1, tzinfo=IST), 71000.0)
    cfg = {"instrument_key_active": "MCX_FO|ACTIVE"}
    with patch("src.services.mcx_data_service.get_historical_candles") as fetch:
        fetch.return_value = active
        df = get_continuous_mcx_history("GOLD", cfg, days=90)

    assert fetch.call_count == 1
    assert len(df) == 30
