"""Tests for src/brain/position_analyser.py."""
import json

import pytest

from src.brain.position_analyser import _parse_response, _truncate_ripple, compare_thesis
from src.brain.schemas import PerAssetSnapshot


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def snapshot():
    return PerAssetSnapshot(
        fundamental_score=7.0,
        technical_score=6.5,
        trend="Bullish",
        rsi=58.0,
        macd_signal="Bullish crossover",
        decision="BUY",
        final_score=6.8,
    )


@pytest.fixture
def trade():
    from datetime import datetime, timedelta
    return {
        "trade_id": "abc123",
        "call_id": "call001",
        "ticker": "RELIANCE.NS",
        "direction": "BUY",
        "asset_class": "equity",
        "entry_price": 2450.0,
        "current_price": 2510.0,
        "unrealized_pnl_inr": 600.0,
        "notional_inr": 10000.0,
        "time_horizon_days": 30,
        "tier": 1,
        "conflict_bucket": "Confirmed",
        "stop_loss": 2350.0,
        "target_price": 2700.0,
        "opened_at": datetime.utcnow() - timedelta(days=12),
        "option_underlying": None,
    }


@pytest.fixture
def bc_data():
    return {
        "call_id": "call001",
        "conviction": 0.82,
        "reasoning": "Strong Q4 earnings beat; crude tailwind for refining margins.",
        "ripple_chain_json": json.dumps({"event": "crude drop", "tier_1": []}),
    }


_VALID_RESPONSE = json.dumps({
    "action": "HOLD",
    "updated_conviction": 0.74,
    "reasoning": "Thesis intact. Revenue growth strong but RSI near overbought.",
    "changes": [
        "Technical: RSI moved 65 → 72",
        "Fundamental: no change",
        "News: positive earnings offset by crude headwinds",
    ],
})


# ---------------------------------------------------------------------------
# _parse_response
# ---------------------------------------------------------------------------

def test_parse_response_valid():
    result = _parse_response(_VALID_RESPONSE)
    assert result["action"] == "HOLD"
    assert result["updated_conviction"] == 0.74
    assert "RSI" in result["reasoning"]
    assert len(result["changes"]) == 3


def test_parse_response_strips_markdown_fences():
    fenced = f"```json\n{_VALID_RESPONSE}\n```"
    result = _parse_response(fenced)
    assert result["action"] == "HOLD"


def test_parse_response_accepts_exit_and_reverse():
    for action in ("EXIT", "REVERSE"):
        raw = json.dumps({
            "action": action,
            "updated_conviction": 0.3,
            "reasoning": "thesis broken",
            "changes": ["A", "B"],
        })
        assert _parse_response(raw)["action"] == action


def test_parse_response_invalid_json_raises():
    with pytest.raises(ValueError, match="non-JSON"):
        _parse_response("not json at all")


def test_parse_response_invalid_action_raises():
    bad = json.dumps({
        "action": "BUY",
        "updated_conviction": 0.5,
        "reasoning": "x",
        "changes": [],
    })
    with pytest.raises(ValueError, match="Invalid action"):
        _parse_response(bad)


def test_parse_response_missing_action_raises():
    bad = json.dumps({"updated_conviction": 0.5, "reasoning": "x", "changes": []})
    with pytest.raises(ValueError, match="Invalid action"):
        _parse_response(bad)


def test_parse_response_conviction_out_of_range_raises():
    bad = json.dumps({
        "action": "HOLD",
        "updated_conviction": 1.5,
        "reasoning": "x",
        "changes": [],
    })
    with pytest.raises(ValueError, match="out of range"):
        _parse_response(bad)


def test_parse_response_non_numeric_conviction_raises():
    bad = json.dumps({
        "action": "HOLD",
        "updated_conviction": "high",
        "reasoning": "x",
        "changes": [],
    })
    with pytest.raises(ValueError, match="Invalid updated_conviction"):
        _parse_response(bad)


def test_parse_response_empty_changes_allowed():
    raw = json.dumps({
        "action": "HOLD",
        "updated_conviction": 0.6,
        "reasoning": "no change",
        "changes": [],
    })
    result = _parse_response(raw)
    assert result["changes"] == []


# ---------------------------------------------------------------------------
# _truncate_ripple
# ---------------------------------------------------------------------------

def test_truncate_ripple_none_returns_na():
    assert _truncate_ripple(None) == "N/A"


def test_truncate_ripple_short_json_unchanged():
    data = json.dumps({"event": "test"})
    assert _truncate_ripple(data) == data


def test_truncate_ripple_long_json_truncated():
    data = json.dumps({"event": "x" * 1000})
    result = _truncate_ripple(data, max_chars=100)
    assert len(result) <= 101  # 100 chars + ellipsis
    assert result.endswith("…")


def test_truncate_ripple_invalid_json_uses_str():
    result = _truncate_ripple("not-json", max_chars=5)
    assert result.startswith("not-j")


# ---------------------------------------------------------------------------
# compare_thesis — integration with FakeLLM
# ---------------------------------------------------------------------------

def test_compare_thesis_uses_llm_and_returns_verdict(
    trade, bc_data, snapshot, patched_llm
):
    patched_llm.set_default(_VALID_RESPONSE)
    result = compare_thesis(bc_data, trade, snapshot)
    assert result["action"] == "HOLD"
    assert result["updated_conviction"] == 0.74
    assert len(patched_llm.calls) == 1
    # Prompt must mention the ticker and original conviction
    assert "RELIANCE.NS" in patched_llm.calls[0]
    assert "0.82" in patched_llm.calls[0]


def test_compare_thesis_raises_on_bad_llm_response(
    trade, bc_data, snapshot, patched_llm
):
    patched_llm.set_default("I cannot answer this.")
    with pytest.raises(ValueError):
        compare_thesis(bc_data, trade, snapshot)
