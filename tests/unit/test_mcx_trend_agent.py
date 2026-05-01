"""Tests for the MCX trend agent."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd


IST = ZoneInfo("Asia/Kolkata")


def _df(n: int, slope: float = 1.0, base: float = 70000.0) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [datetime(2026, 1, 1, tzinfo=IST) + timedelta(days=i) for i in range(n)]
    )
    closes = [base + i * slope for i in range(n)]
    return pd.DataFrame({
        "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": [1000] * n, "oi": [5000] * n,
    }, index=idx)


def test_trend_agent_returns_unknown_for_empty_df(patched_llm):
    from src.agents.commodity.trend_agent_mcx import run_mcx_trend_analysis
    patched_llm.set_default("nope")
    result = run_mcx_trend_analysis("GOLD", pd.DataFrame())
    assert result["trend_direction"] == "Unknown"


def test_trend_agent_returns_uptrend_for_rising_series(patched_llm):
    from src.agents.commodity.trend_agent_mcx import run_mcx_trend_analysis
    patched_llm.set_default("Up.")
    df = _df(220, slope=10.0)
    result = run_mcx_trend_analysis("GOLD", df)
    assert "Uptrend" in result["trend_direction"]
    assert result["cagr_5y"] is not None


def test_trend_agent_returns_metrics_keys(patched_llm):
    from src.agents.commodity.trend_agent_mcx import run_mcx_trend_analysis
    patched_llm.set_default("ok")
    df = _df(120)
    result = run_mcx_trend_analysis("GOLD", df)
    for k in ("cagr_5y", "historical_volatility", "max_drawdown",
              "trend_direction", "trend_strength", "summary"):
        assert k in result
