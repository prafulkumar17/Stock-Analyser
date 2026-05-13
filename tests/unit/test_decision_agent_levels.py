"""decision_agent.run_decision_analysis must emit stop/target oriented by direction.

The historical bug: the rule-based fallback always computed stop = support
(below current) and target = resistance (above current), regardless of
whether the LLM returned BUY or SELL. For SELL decisions those landed
inverted and every short auto-closed at a loss.
"""
from unittest.mock import patch

from src.agents.decision_agent import run_decision_analysis


def _agent_inputs(score):
    """Build inputs that produce a `score`-weighted result."""
    return {
        "fundamental_result": {"score": score, "summary": "f"},
        "technical_result": {
            "score": score, "summary": "t", "current_price": 100.0,
            "support": 90.0, "resistance": 110.0, "atr": 2.0,
        },
        "trend_result": {"summary": "tr"},
        "news_result": {"score": score, "summary": "n"},
    }


def test_sell_rule_decision_emits_below_entry_target():
    """Score <= 3 → rule SELL → fallback levels must orient as short."""
    with patch("src.agents.decision_agent._llm_decide", return_value={}):
        out = run_decision_analysis(ticker="X.NS", **_agent_inputs(score=2.0))
    assert out["decision"] == "SELL"
    # SELL: target should be BELOW current price (100), stop ABOVE
    assert out["target_price"] < 100, f"target {out['target_price']} not below 100"
    assert out["stop_loss"] > 100, f"stop {out['stop_loss']} not above 100"


def test_buy_rule_decision_emits_above_entry_target():
    """Score >= 7 → rule BUY → long-style levels (target above, stop below)."""
    with patch("src.agents.decision_agent._llm_decide", return_value={}):
        out = run_decision_analysis(ticker="X.NS", **_agent_inputs(score=8.0))
    assert out["decision"] == "BUY"
    assert out["target_price"] > 100
    assert out["stop_loss"] < 100


def test_llm_override_to_sell_re_orients_levels():
    """Rule says BUY (score=8) but LLM overrides to SELL → levels must flip."""
    with patch("src.agents.decision_agent._llm_decide",
               return_value={"decision": "SELL"}):
        out = run_decision_analysis(ticker="X.NS", **_agent_inputs(score=8.0))
    assert out["decision"] == "SELL"
    assert out["target_price"] < 100
    assert out["stop_loss"] > 100


def test_llm_supplied_levels_pass_through():
    """If LLM emits its own STOP_LOSS/TARGET, they replace the rule fallback.
    (The defensive swap in ledger.PaperTradeLedger.open_trade still catches
    inversions at trade-creation time — this layer just respects LLM intent.)"""
    with patch("src.agents.decision_agent._llm_decide", return_value={
        "decision": "SELL", "stop_loss": 105.0, "target": 92.0,
    }):
        out = run_decision_analysis(ticker="X.NS", **_agent_inputs(score=2.0))
    assert out["stop_loss"] == 105.0
    assert out["target_price"] == 92.0


def test_hold_decision_uses_long_style_fallback():
    """HOLD doesn't produce trades, but levels should still be sensible (long-style)."""
    with patch("src.agents.decision_agent._llm_decide", return_value={}):
        out = run_decision_analysis(ticker="X.NS", **_agent_inputs(score=5.0))
    assert out["decision"] == "HOLD"
    # HOLD falls through to long-style — target above, stop below
    assert out["target_price"] > 100
    assert out["stop_loss"] < 100
