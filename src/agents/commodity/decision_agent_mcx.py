"""
Commodity Decision Agent — combines macro / technical / trend / news scores
into a final BUY/HOLD/SELL with ATR-based stop/target snapped to MCX
contract tick sizes.

Weights: macro 0.20, technical 0.35, trend 0.25, news 0.20.
ATR multiples: stop = 1.5x, target = 3.0x.
"""
import logging
import math

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp


logger = logging.getLogger(__name__)


WEIGHTS = {"macro": 0.20, "technical": 0.35, "trend": 0.25, "news": 0.20}
ATR_STOP_MULT = 1.5
ATR_TARGET_MULT = 3.0


# trend_direction from trend node uses long-form labels (Uptrend/Downtrend/Sideways);
# technical node's "trend" field uses Bullish/Bearish — different vocabularies, different consumers.
_TREND_TO_SCORE = {
    "Strong Uptrend":   9.0,
    "Uptrend":          8.0,
    "Sideways":         5.0,
    "Downtrend":        2.0,
    "Strong Downtrend": 1.0,
    "Unknown":          5.0,
}


DECISION_SYSTEM_PROMPT = """You are a senior commodities advisor making a
final BUY/HOLD/SELL recommendation on an MCX commodity future.

Return your response in this exact format:
DECISION: [BUY/HOLD/SELL]
CONFIDENCE: [0-100]
ENTRY: [price]
STOP_LOSS: [price]
TARGET: [price]
REASONING: [3-5 sentence explanation]"""


def run_mcx_decision_analysis(
    *,
    symbol: str,
    symbol_cfg: dict,
    macro: dict,
    technical: dict,
    trend: dict,
    news: dict,
) -> dict:
    macro_s = float(macro.get("score") or 5.0)
    tech_s = float(technical.get("score") or 5.0)
    news_s = float(news.get("score") or 5.0)
    trend_s = _TREND_TO_SCORE.get(trend.get("trend_direction") or "Unknown", 5.0)

    final = round(
        macro_s * WEIGHTS["macro"]
        + tech_s * WEIGHTS["technical"]
        + trend_s * WEIGHTS["trend"]
        + news_s * WEIGHTS["news"],
        1,
    )

    if final >= 7.0:
        rule_decision = "BUY"
    elif final <= 3.0:
        rule_decision = "SELL"
    else:
        rule_decision = "HOLD"

    confidence = max(0.0, min(100.0, round(final * 10, 1)))

    price = technical.get("current_price")
    atr = technical.get("atr")
    tick = float(symbol_cfg.get("tick_size") or 0.01)

    if price is None or atr is None or atr <= 0:
        levels = {"entry_price": None, "stop_loss": None, "target_price": None}
        if rule_decision != "HOLD":
            logger.warning(
                "[MCX:%s] decision: missing price/atr → forcing HOLD", symbol)
            rule_decision = "HOLD"
    else:
        if rule_decision == "BUY":
            raw_stop = price - ATR_STOP_MULT * atr
            raw_target = price + ATR_TARGET_MULT * atr
        elif rule_decision == "SELL":
            raw_stop = price + ATR_STOP_MULT * atr
            raw_target = price - ATR_TARGET_MULT * atr
        else:
            raw_stop = raw_target = None
        levels = {
            "entry_price": _snap(price, tick),
            "stop_loss": _snap(raw_stop, tick) if raw_stop is not None else None,
            "target_price": _snap(raw_target, tick) if raw_target is not None else None,
        }

    llm_override = _llm_decide(symbol, macro, technical, trend, news, final, rule_decision)

    decision = llm_override.get("decision", rule_decision)
    return {
        "decision": decision,
        "confidence": llm_override.get("confidence", confidence),
        "entry_price": levels["entry_price"],
        "stop_loss": levels["stop_loss"],
        "target_price": levels["target_price"],
        "reasoning": llm_override.get("reasoning", f"Weighted score {final}/10 ({rule_decision})"),
        "final_score": final,
        "lot_size": symbol_cfg.get("lot_size"),
        "lot_unit": symbol_cfg.get("lot_unit"),
    }


def _snap(value: float, tick: float) -> float:
    """Round to the nearest tick."""
    if tick <= 0:
        return round(value, 4)
    n_ticks = round(value / tick)
    snapped = n_ticks * tick
    if tick < 1:
        decimals = math.ceil(-math.log10(tick))
    else:
        decimals = 2
    return round(snapped, decimals)


def _llm_decide(
    symbol: str, macro: dict, technical: dict, trend: dict, news: dict,
    final: float, rule_decision: str,
) -> dict:
    try:
        llm = _llm_provider.get_llm_for_reasoning()
        prompt = f"""Final recommendation for MCX {symbol}.

MACRO: Score={macro.get('score')}/10
TECHNICAL: Score={technical.get('score')}/10, Trend={technical.get('trend')}, ATR={technical.get('atr')}, Price={technical.get('current_price')}
TREND: Direction={trend.get('trend_direction')}
NEWS: Score={news.get('score')}/10, Sentiment={news.get('sentiment')}
Weighted score: {final}/10 (rule decision: {rule_decision})

Provide your final recommendation."""
        msgs = [SystemMessage(content=DECISION_SYSTEM_PROMPT),
                HumanMessage(content=prompt)]
        set_llm_context(LLMCallContext(
            agent_name="decision_agent_mcx",
            call_purpose="MCX BUY/HOLD/SELL decision",
            ticker=symbol,
            asset_class="MCX",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        return _parse(llm.invoke(msgs).content)
    except Exception as e:
        logger.warning("[MCX:%s] decision LLM unavailable: %s", symbol, e)
        return {}


def _parse(text: str) -> dict:
    out: dict = {}
    for line in (text or "").strip().splitlines():
        line = line.strip()
        if line.startswith("DECISION:"):
            d = line.split(":", 1)[1].strip().upper()
            if d in ("BUY", "HOLD", "SELL"):
                out["decision"] = d
        elif line.startswith("CONFIDENCE:"):
            try:
                out["confidence"] = float(line.split(":", 1)[1].strip().rstrip("%"))
            except ValueError:
                pass
        elif line.startswith("REASONING:"):
            out["reasoning"] = line.split(":", 1)[1].strip()
    return out
