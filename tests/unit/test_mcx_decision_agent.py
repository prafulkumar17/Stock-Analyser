"""Tests for the MCX decision agent."""


def _gold_cfg():
    return {"name": "Gold", "lot_size": 100, "lot_unit": "grams", "tick_size": 1.0}


def _natgas_cfg():
    return {"name": "Natural Gas", "lot_size": 1250, "lot_unit": "mmBtu", "tick_size": 0.10}


def test_decision_buy_when_weighted_score_high(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default(
        "DECISION: BUY\nCONFIDENCE: 80\nENTRY: 71800\nSTOP_LOSS: 71500\nTARGET: 72500\nREASONING: bullish setup"
    )
    result = run_mcx_decision_analysis(
        symbol="GOLD",
        symbol_cfg=_gold_cfg(),
        macro={"score": 8.0},
        technical={"score": 8.0, "atr": 200.0, "current_price": 71850.0,
                   "support": 71500.0, "resistance": 72200.0, "trend": "Bullish"},
        trend={"trend_direction": "Uptrend"},
        news={"score": 7.0, "sentiment": "Bullish"},
    )
    assert result["decision"] == "BUY"
    assert result["lot_size"] == 100
    assert result["lot_unit"] == "grams"


def test_decision_sell_when_weighted_score_low(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default(
        "DECISION: SELL\nCONFIDENCE: 80\nENTRY: 71850\nSTOP_LOSS: 72200\nTARGET: 71200\nREASONING: bearish"
    )
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 2.0}, technical={"score": 2.0, "atr": 200.0,
                                         "current_price": 71850.0,
                                         "trend": "Bearish"},
        trend={"trend_direction": "Downtrend"},
        news={"score": 2.0, "sentiment": "Bearish"},
    )
    assert result["decision"] == "SELL"


def test_decision_atr_levels_for_buy_with_1_5_and_3_0_multiples(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default("")
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 8.0},
        technical={"score": 8.0, "atr": 200.0, "current_price": 71850.0,
                   "trend": "Bullish"},
        trend={"trend_direction": "Uptrend"},
        news={"score": 7.0, "sentiment": "Bullish"},
    )
    # stop=71850-300=71550, target=71850+600=72450 (tick=1.0 so identity)
    assert result["stop_loss"] == 71550.0
    assert result["target_price"] == 72450.0


def test_decision_atr_levels_for_sell_invert(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default("")
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 2.0},
        technical={"score": 2.0, "atr": 200.0, "current_price": 71850.0,
                   "trend": "Bearish"},
        trend={"trend_direction": "Downtrend"},
        news={"score": 2.0, "sentiment": "Bearish"},
    )
    # SELL: stop=71850+300=72150, target=71850-600=71250
    assert result["stop_loss"] == 72150.0
    assert result["target_price"] == 71250.0


def test_decision_snaps_levels_to_natgas_tick(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default("")
    result = run_mcx_decision_analysis(
        symbol="NATURALGAS", symbol_cfg=_natgas_cfg(),
        macro={"score": 8.0},
        technical={"score": 8.0, "atr": 0.057, "current_price": 2.347,
                   "trend": "Bullish"},
        trend={"trend_direction": "Uptrend"},
        news={"score": 7.0, "sentiment": "Bullish"},
    )
    # Stop = 2.347 - 1.5*0.057 = 2.2615 → snap to 2.3
    # Target = 2.347 + 3.0*0.057 = 2.518 → snap to 2.5
    assert result["stop_loss"] == 2.3
    assert result["target_price"] == 2.5


def test_decision_returns_hold_when_atr_or_price_missing(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default("")
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 5.0},
        technical={"score": 5.0, "atr": None, "current_price": None,
                   "trend": "Unknown"},
        trend={"trend_direction": "Unknown"},
        news={"score": 5.0, "sentiment": "Neutral"},
    )
    assert result["decision"] == "HOLD"
    assert result["stop_loss"] is None
    assert result["target_price"] is None


def test_buy_uses_llm_levels_when_atr_missing(patched_llm):
    """When ATR is unavailable, the LLM's STOP_LOSS/TARGET should be used
    (currently they are discarded by _parse, so the call ships with None levels)."""
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default(
        "DECISION: BUY\nCONFIDENCE: 80\nENTRY: 71850\n"
        "STOP_LOSS: 71000\nTARGET: 73000\nREASONING: bullish, no ATR available"
    )
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 8.0},
        technical={"score": 8.0, "atr": None, "current_price": 71850.0,
                   "trend": "Bullish"},
        trend={"trend_direction": "Uptrend"},
        news={"score": 7.0, "sentiment": "Bullish"},
    )
    assert result["decision"] == "BUY"
    # LLM levels are direction-correct (stop below, target above) → used verbatim.
    assert result["stop_loss"] == 71000.0
    assert result["target_price"] == 73000.0


def test_buy_percentage_fallback_when_no_atr_and_no_llm_levels(patched_llm):
    """With no ATR and no LLM levels, fall back to a direction-oriented
    percentage band off the current price (3% stop / 6% target for BUY)."""
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default(
        "DECISION: BUY\nCONFIDENCE: 80\nREASONING: bullish but provided no price levels"
    )
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 8.0},
        technical={"score": 8.0, "atr": None, "current_price": 1000.0,
                   "trend": "Bullish"},
        trend={"trend_direction": "Uptrend"},
        news={"score": 7.0, "sentiment": "Bullish"},
    )
    assert result["decision"] == "BUY"
    assert result["stop_loss"] == 970.0    # 1000 * (1 - 0.03)
    assert result["target_price"] == 1060.0  # 1000 * (1 + 0.06)


def test_buy_forced_to_hold_when_levels_uncomputable(patched_llm):
    """If the LLM overrides to BUY but no levels can be computed (no price,
    no ATR, no usable LLM levels), the decision must be forced back to HOLD
    so no directional call is emitted without an exit plan."""
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default(
        "DECISION: BUY\nCONFIDENCE: 80\nREASONING: bullish vibes, no data"
    )
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 5.0},
        technical={"score": 5.0, "atr": None, "current_price": None,
                   "trend": "Unknown"},
        trend={"trend_direction": "Unknown"},
        news={"score": 5.0, "sentiment": "Neutral"},
    )
    assert result["decision"] == "HOLD"
    assert result["stop_loss"] is None
    assert result["target_price"] is None


def test_decision_weighted_score_uses_commodity_weights(patched_llm):
    from src.agents.commodity.decision_agent_mcx import run_mcx_decision_analysis
    patched_llm.set_default("")
    result = run_mcx_decision_analysis(
        symbol="GOLD", symbol_cfg=_gold_cfg(),
        macro={"score": 10.0},
        technical={"score": 10.0, "atr": 100.0, "current_price": 70000.0,
                   "trend": "Bullish"},
        trend={"trend_direction": "Uptrend", "trend_strength": "Strong"},
        news={"score": 5.0, "sentiment": "Neutral"},
    )
    # Macro 10*0.20=2.0, Tech 10*0.35=3.5, Trend Uptrend→8 * 0.25=2.0, News 5*0.20=1.0 = 8.5
    assert 8.0 <= result["final_score"] <= 9.0
