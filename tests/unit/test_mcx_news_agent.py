"""Tests for the MCX news agent."""
from unittest.mock import patch


def _cfg():
    return {
        "name": "Crude Oil",
        "news_keywords": ["crude", "OPEC", "WTI", "Brent", "oil inventory"],
    }


def test_news_agent_uses_keywords_not_symbol_for_query(patched_llm):
    from src.agents.commodity.news_agent_mcx import run_mcx_news_analysis
    patched_llm.set_default("SENTIMENT: Neutral\nSCORE: 5\nCATALYSTS:\nSUMMARY: ok")
    captured = {}

    def _fake(query, **kwargs):
        captured["query"] = query
        return []

    with patch("src.agents.commodity.news_agent_mcx.get_company_news",
               side_effect=_fake):
        run_mcx_news_analysis("CRUDEOIL", _cfg())
    assert "crude" in captured["query"].lower() or "OPEC" in captured["query"]


def test_news_agent_returns_neutral_on_no_articles(patched_llm):
    from src.agents.commodity.news_agent_mcx import run_mcx_news_analysis
    patched_llm.set_default("SENTIMENT: Neutral\nSCORE: 5\nCATALYSTS:\nSUMMARY: none")
    with patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=[]):
        result = run_mcx_news_analysis("CRUDEOIL", _cfg())
    assert result["sentiment"] == "Neutral"
    assert result["score"] == 5.0
    assert result["positive_count"] == 0


def test_news_agent_classifies_articles(patched_llm):
    from src.agents.commodity.news_agent_mcx import run_mcx_news_analysis
    patched_llm.set_default(
        "SENTIMENT: Bullish\nSCORE: 7\nCATALYSTS: OPEC cut\nSUMMARY: bullish on supply cut"
    )
    articles = [
        {"title": "OPEC announces production cut, crude surges", "summary": "supply tight"},
        {"title": "WTI breaks $90, bullish momentum", "summary": "buying"},
        {"title": "Brent rallies on geopolitical risk", "summary": ""},
    ]
    with patch("src.agents.commodity.news_agent_mcx.get_company_news", return_value=articles):
        result = run_mcx_news_analysis("CRUDEOIL", _cfg())
    assert result["score"] == 7.0
    assert result["sentiment"] == "Bullish"
    assert "OPEC cut" in result["catalysts"]
