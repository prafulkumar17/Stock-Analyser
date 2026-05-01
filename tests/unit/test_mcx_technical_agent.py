"""Tests for the MCX technical agent."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

import pandas as pd


IST = ZoneInfo("Asia/Kolkata")


def _make_df(n: int, slope: float = 1.0, base: float = 70000.0) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [datetime(2026, 1, 1, tzinfo=IST) + timedelta(days=i) for i in range(n)]
    )
    closes = [base + i * slope for i in range(n)]
    return pd.DataFrame({
        "open":   closes,
        "high":   [c + 50 for c in closes],
        "low":    [c - 50 for c in closes],
        "close":  closes,
        "volume": [1000] * n,
        "oi":     [5000] * n,
    }, index=idx)


def _cfg():
    return {
        "instrument_key_active": "MCX_FO|G",
        "instrument_key_previous": None,
    }


def test_technical_agent_neutral_when_history_empty(patched_llm):
    from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
    patched_llm.set_default("Insufficient data.")
    with patch(
        "src.agents.commodity.technical_agent_mcx.get_continuous_mcx_history",
        return_value=pd.DataFrame(),
    ):
        result = run_mcx_technical_analysis("GOLD", _cfg())
    assert result["score"] == 5.0
    assert result["trend"] == "Unknown"
    assert result["history_df"].empty


def test_technical_agent_neutral_when_history_too_short(patched_llm):
    from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
    patched_llm.set_default("Insufficient data.")
    with patch(
        "src.agents.commodity.technical_agent_mcx.get_continuous_mcx_history",
        return_value=_make_df(20),
    ):
        result = run_mcx_technical_analysis("GOLD", _cfg())
    assert result["score"] == 5.0
    assert result["trend"] == "Unknown"


def test_technical_agent_uptrend_scores_above_5(patched_llm):
    from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
    patched_llm.set_default("Bullish.")
    df = _make_df(220, slope=10.0)
    with patch(
        "src.agents.commodity.technical_agent_mcx.get_continuous_mcx_history",
        return_value=df,
    ):
        result = run_mcx_technical_analysis("GOLD", _cfg())
    assert result["trend"] == "Bullish"
    assert result["score"] > 5.0
    assert result["current_price"] > 0
    assert result["atr"] is not None
    assert isinstance(result["history_df"], pd.DataFrame)
    assert len(result["history_df"]) == 220


def test_technical_agent_downtrend_scores_below_5(patched_llm):
    from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
    patched_llm.set_default("Bearish.")
    df = _make_df(220, slope=-10.0, base=80000.0)
    with patch(
        "src.agents.commodity.technical_agent_mcx.get_continuous_mcx_history",
        return_value=df,
    ):
        result = run_mcx_technical_analysis("GOLD", _cfg())
    assert result["trend"] == "Bearish"
    assert result["score"] < 5.0


def test_technical_agent_includes_atr_and_levels(patched_llm):
    from src.agents.commodity.technical_agent_mcx import run_mcx_technical_analysis
    patched_llm.set_default("OK.")
    df = _make_df(120, slope=5.0)
    with patch(
        "src.agents.commodity.technical_agent_mcx.get_continuous_mcx_history",
        return_value=df,
    ):
        result = run_mcx_technical_analysis("GOLD", _cfg())
    assert result["atr"] is not None
    assert result["support"] is not None
    assert result["resistance"] is not None
    assert result["rsi"] is not None
