"""Tests for the commodity orchestrator."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

import pandas as pd


IST = ZoneInfo("Asia/Kolkata")


def _df(n: int) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [datetime(2026, 1, 1, tzinfo=IST) + timedelta(days=i) for i in range(n)]
    )
    return pd.DataFrame({
        "open": [70000 + i for i in range(n)],
        "high": [70050 + i for i in range(n)],
        "low":  [69950 + i for i in range(n)],
        "close": [70000 + i for i in range(n)],
        "volume": [1000] * n, "oi": [5000] * n,
    }, index=idx)


def test_unknown_symbol_returns_hold(patched_llm):
    from src.agents.commodity.orchestrator import run_commodity_analysis
    patched_llm.set_default("ok")
    report = run_commodity_analysis("WOMBAT")
    assert report["recommendation"]["decision"] == "HOLD"
    assert "not in MCX universe" in report["recommendation"]["reasoning"]


def test_known_symbol_runs_full_pipeline(patched_llm):
    from src.agents.commodity.orchestrator import run_commodity_analysis

    patched_llm.set_default(
        "TREND: Bullish\nSCORE: 7\nOBSERVATIONS: ok\n"
        "SENTIMENT: Bullish\nSCORE: 7\nCATALYSTS: Fed pivot\nSUMMARY: bullish\n"
        "DECISION: BUY\nCONFIDENCE: 75\nREASONING: macro+tech aligned"
    )
    with patch(
        "src.services.mcx_data_service.get_historical_candles",
        return_value=_df(220),
    ), patch(
        "src.agents.commodity.macro_agent.get_company_news", return_value=[],
    ), patch(
        "src.agents.commodity.news_agent_mcx.get_company_news", return_value=[],
    ), patch(
        "src.agents.commodity.research_agent_mcx.run_commodity_research",
        return_value={"moneycontrol_news": [], "key_developments": [],
                      "risks": [], "research_summary": ""},
    ):
        report = run_commodity_analysis("GOLD")

    assert report["company"]["ticker"] == "GOLD"
    assert report["recommendation"]["decision"] in ("BUY", "HOLD", "SELL")
    assert report["technical"]["score"] is not None
    assert report["fundamental"]["pe_ratio"] is None
    assert report["fundamental"]["roe"] is None
    assert report["recommendation"]["final_score"] is not None


def test_orchestrator_returns_serializable_dict(patched_llm):
    from src.agents.commodity.orchestrator import run_commodity_analysis
    patched_llm.set_default("DECISION: HOLD\nREASONING: neutral")
    with patch("src.services.mcx_data_service.get_historical_candles",
               return_value=pd.DataFrame()), \
         patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]), \
         patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=[]):
        report = run_commodity_analysis("GOLD")
    import json
    json.dumps(report, default=str)  # must not raise


def test_per_asset_snapshot_carries_commodity_metadata(patched_llm):
    from src.agents.commodity.orchestrator import run_commodity_analysis
    patched_llm.set_default("")
    with patch("src.services.mcx_data_service.get_historical_candles",
               return_value=pd.DataFrame()), \
         patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]), \
         patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=[]):
        report = run_commodity_analysis("GOLD")
    md = report.get("commodity_metadata", {})
    assert md["lot_size"] == 100
    assert md["lot_unit"] == "grams"
    assert "macro_score" in md
