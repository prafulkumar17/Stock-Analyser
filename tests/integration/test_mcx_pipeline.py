"""End-to-end /stock/analyze tests covering the equity vs MCX dispatch."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient


IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def client():
    from src.main import app
    return TestClient(app)


def _df(n: int) -> pd.DataFrame:
    idx = pd.DatetimeIndex(
        [datetime(2026, 1, 1, tzinfo=IST) + timedelta(days=i) for i in range(n)]
    )
    closes = [70000 + i * 5 for i in range(n)]
    return pd.DataFrame({
        "open": closes, "high": [c + 50 for c in closes],
        "low": [c - 50 for c in closes], "close": closes,
        "volume": [1000] * n, "oi": [5000] * n,
    }, index=idx)


def test_gold_routes_to_commodity_pipeline(client, patched_llm, monkeypatch):
    patched_llm.set_default(
        "TREND: Bullish\nSCORE: 7\nDECISION: BUY\nCONFIDENCE: 75\nREASONING: ok"
    )
    monkeypatch.setattr("src.api.stock_routes._save_analysis", lambda *a, **k: None)

    with patch("src.services.mcx_data_service.get_historical_candles",
               return_value=_df(220)), \
         patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]), \
         patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=[]), \
         patch("src.agents.commodity.research_agent_mcx.run_commodity_research",
               return_value={"moneycontrol_news": [], "key_developments": [],
                             "risks": [], "research_summary": ""}):
        resp = client.post("/stock/analyze/GOLD")

    assert resp.status_code == 200
    body = resp.json()
    assert body["company"]["ticker"] == "GOLD"
    assert body["company"]["sector"] == "Commodities"
    assert body["recommendation"]["decision"] in ("BUY", "HOLD", "SELL")
    assert "commodity_metadata" in body
    assert body["commodity_metadata"]["lot_size"] == 100


def test_mcx_prefix_also_dispatches(client, patched_llm, monkeypatch):
    patched_llm.set_default("DECISION: HOLD\nREASONING: neutral")
    monkeypatch.setattr("src.api.stock_routes._save_analysis", lambda *a, **k: None)
    with patch("src.services.mcx_data_service.get_historical_candles",
               return_value=pd.DataFrame()), \
         patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]), \
         patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=[]):
        resp = client.post("/stock/analyze/MCX_CRUDEOIL")
    assert resp.status_code == 200
    assert resp.json()["company"]["ticker"] == "CRUDEOIL"


def test_equity_ticker_still_routes_to_equity_pipeline(client, patched_llm, monkeypatch):
    monkeypatch.setattr("src.api.stock_routes._save_analysis", lambda *a, **k: None)

    called = {"equity": 0, "commodity": 0}

    def _fake_equity(ticker):
        called["equity"] += 1
        return {"company": {"ticker": ticker, "name": "Reliance",
                            "industry": "Energy", "sector": "Energy"},
                "technical": {"trend": "Bullish", "score": 6.0},
                "fundamental": {"score": 6.0},
                "trend": {"trend_direction": "Uptrend"},
                "news": {"sentiment": "Bullish", "score": 6.0},
                "recommendation": {"decision": "HOLD", "confidence": 50.0,
                                   "final_score": 6.0, "reasoning": "ok"},
                "research": None}

    def _fake_commodity(symbol):
        called["commodity"] += 1
        raise AssertionError("should not be called for equity ticker")

    monkeypatch.setattr("src.api.stock_routes.run_analysis", _fake_equity)
    monkeypatch.setattr("src.api.stock_routes.run_commodity_analysis", _fake_commodity)

    resp = client.post("/stock/analyze/RELIANCE.NS")
    assert resp.status_code == 200
    assert called["equity"] == 1
    assert called["commodity"] == 0


def test_unknown_ticker_returns_4xx_not_5xx(client, patched_llm, monkeypatch):
    monkeypatch.setattr("src.api.stock_routes._save_analysis", lambda *a, **k: None)
    patched_llm.set_default("")

    def _fake_equity(ticker):
        return {"error": f"Failed to resolve ticker: {ticker} not found"}

    monkeypatch.setattr("src.api.stock_routes.run_analysis", _fake_equity)
    resp = client.post("/stock/analyze/UNKNOWN12345")
    assert resp.status_code == 400
