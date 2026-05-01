"""Tests for the commodity macro agent."""
from unittest.mock import patch


def _gold_cfg():
    return {
        "name": "Gold",
        "primary_macro_drivers": ["USD_INDEX", "US_REAL_YIELDS", "INR_USD"],
        "news_keywords": ["gold", "bullion", "fed", "real yield", "inflation"],
    }


def test_macro_agent_returns_neutral_default_on_no_news(patched_llm):
    from src.agents.commodity.macro_agent import run_macro_analysis
    patched_llm.set_default("Macro narrative: balanced.")
    with patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]):
        result = run_macro_analysis("GOLD", _gold_cfg())
    assert 0 <= result["score"] <= 10
    assert result["score"] == 5.0
    assert "macro_narrative" in result


def test_macro_agent_bullish_keywords_score_above_5(patched_llm):
    from src.agents.commodity.macro_agent import run_macro_analysis
    patched_llm.set_default("Bullish setup on Fed pivot.")
    articles = [
        {"title": "Fed signals dovish pivot, real yields drop", "summary": "inflation hedge appeal"},
        {"title": "Gold surges on weak USD", "summary": "central banks buy bullion"},
        {"title": "Real yield decline supports gold", "summary": ""},
    ]
    with patch("src.agents.commodity.macro_agent.get_company_news", return_value=articles):
        result = run_macro_analysis("GOLD", _gold_cfg())
    assert result["score"] > 5.0


def test_macro_agent_bearish_keywords_score_below_5(patched_llm):
    from src.agents.commodity.macro_agent import run_macro_analysis
    patched_llm.set_default("Bearish: hawkish Fed.")
    articles = [
        {"title": "Fed hikes rates, USD strengthens, gold falls", "summary": "outflows"},
        {"title": "Bullion ETFs see record outflows", "summary": "investors flee"},
        {"title": "Real yields surge — bearish for gold", "summary": ""},
    ]
    with patch("src.agents.commodity.macro_agent.get_company_news", return_value=articles):
        result = run_macro_analysis("GOLD", _gold_cfg())
    assert result["score"] < 5.0


def test_macro_agent_filters_news_by_keywords_in_query(patched_llm):
    from src.agents.commodity.macro_agent import run_macro_analysis
    patched_llm.set_default("Neutral.")
    captured = {}

    def _fake_news(query, **kwargs):
        captured["query"] = query
        return []

    with patch("src.agents.commodity.macro_agent.get_company_news", side_effect=_fake_news):
        run_macro_analysis("GOLD", _gold_cfg())

    assert any(kw in captured["query"].lower() for kw in _gold_cfg()["news_keywords"])


def test_macro_agent_swallows_llm_exception(patched_llm):
    from src.agents.commodity.macro_agent import run_macro_analysis

    def _explode(_):
        raise RuntimeError("LLM down")

    patched_llm.invoke = _explode
    with patch("src.agents.commodity.macro_agent.get_company_news", return_value=[]):
        result = run_macro_analysis("GOLD", _gold_cfg())
    assert "score" in result
    assert "macro_narrative" in result
