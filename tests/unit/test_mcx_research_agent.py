"""Tests for the MCX research agent."""
from unittest.mock import patch


def test_research_skips_for_hold(patched_llm):
    from src.agents.commodity.research_agent_mcx import run_mcx_research
    result = run_mcx_research(
        symbol="GOLD", decision="HOLD",
        macro={"macro_narrative": ""}, technical={}, news={},
    )
    assert result is None


def test_research_runs_for_buy_and_returns_brief(patched_llm):
    from src.agents.commodity.research_agent_mcx import run_mcx_research
    patched_llm.set_default(
        "KEY_DEVELOPMENTS:\n- Fed dovish\n- USD weak\n"
        "RISKS:\n- Hawkish surprise\n"
        "RESEARCH_SUMMARY: Bullish setup."
    )
    with patch(
        "src.agents.commodity.research_agent_mcx.run_commodity_research",
        return_value={"moneycontrol_news": [], "key_developments": [], "risks": [],
                      "research_summary": "Source brief"},
    ):
        result = run_mcx_research(
            symbol="GOLD", decision="BUY",
            macro={"macro_narrative": "USD softness, real yields down"},
            technical={"trend": "Bullish", "rsi": 65, "current_price": 71800.0},
            news={"sentiment": "Bullish"},
        )
    assert result is not None
    assert "key_developments" in result
    assert "risks" in result
    assert "research_summary" in result
    assert any("Fed" in d for d in result["key_developments"])


def test_research_returns_brief_on_llm_failure(patched_llm):
    from src.agents.commodity.research_agent_mcx import run_mcx_research

    def _explode(_):
        raise RuntimeError("LLM down")
    patched_llm.invoke = _explode
    with patch(
        "src.agents.commodity.research_agent_mcx.run_commodity_research",
        return_value={"moneycontrol_news": [], "key_developments": [], "risks": [],
                      "research_summary": "fallback"},
    ):
        result = run_mcx_research(
            symbol="GOLD", decision="BUY",
            macro={}, technical={}, news={},
        )
    assert result is not None
    assert "research_summary" in result
