"""
Commodity Decision Agent — combines macro / technical / trend / news scores
into a final BUY/HOLD/SELL with ATR-based stop/target snapped to MCX
contract tick sizes.

Weights: macro 0.20, technical 0.35, trend 0.25, news 0.20.
ATR multiples: stop = 1.5x, target = 3.0x.
"""
import logging
import math
from typing import Optional

from langchain_core.messages import HumanMessage, SystemMessage

import src.ai.llm_provider as _llm_provider
from src.ai.llm_call_context import LLMCallContext, set_llm_context, get_pipeline_timestamp


logger = logging.getLogger(__name__)


WEIGHTS = {"macro": 0.20, "technical": 0.35, "trend": 0.25, "news": 0.20}
ATR_STOP_MULT = 1.5
ATR_TARGET_MULT = 3.0

# Fallback percentage band off the price reference, used only when ATR-based
# levels are unavailable AND the LLM gave no usable levels. 1:2 risk/reward,
# mirroring the 1.5x/3.0x ATR ratio.
FALLBACK_STOP_PCT = 0.03
FALLBACK_TARGET_PCT = 0.06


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

    # Run the LLM first so stop/target are oriented by the FINAL direction, not
    # the score-based one (a flipped decision otherwise gets levels on the wrong
    # side). The LLM may also supply usable levels when ATR is unavailable.
    llm_override = _llm_decide(symbol, macro, technical, trend, news, final, rule_decision)
    decision = llm_override.get("decision", rule_decision)

    price = technical.get("current_price")
    atr = technical.get("atr")
    tick = float(symbol_cfg.get("tick_size") or 0.01)

    entry_price, stop_loss, target_price = _compute_levels(
        decision=decision, price=price, atr=atr, tick=tick, llm=llm_override,
    )

    reasoning = llm_override.get("reasoning", f"Weighted score {final}/10 ({rule_decision})")

    # Hard guard: never emit a directional call without BOTH exit levels. If we
    # couldn't compute them (no price/ATR and no usable LLM levels), downgrade to
    # HOLD so the brain doesn't open an un-stopped MCX position.
    if decision in ("BUY", "SELL") and (stop_loss is None or target_price is None):
        logger.warning(
            "[MCX:%s] %s signal lacks computable stop/target → forcing HOLD",
            symbol, decision)
        decision = "HOLD"
        reasoning = (f"Signal suppressed: no stop/target computable for {symbol} "
                     f"(missing price/ATR and no usable LLM levels). {reasoning}")

    return {
        "decision": decision,
        "confidence": llm_override.get("confidence", confidence),
        "entry_price": entry_price,
        "stop_loss": stop_loss,
        "target_price": target_price,
        "reasoning": reasoning,
        "final_score": final,
        "lot_size": symbol_cfg.get("lot_size"),
        "lot_unit": symbol_cfg.get("lot_unit"),
    }


def _compute_levels(
    *, decision: str, price: Optional[float], atr: Optional[float],
    tick: float, llm: dict,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Return (entry_price, stop_loss, target_price), snapped to tick.

    Fallback order for BUY/SELL:
      1. ATR-based off current price (primary).
      2. LLM-provided levels, accepted only if direction-correct vs the price ref.
      3. Direction-oriented percentage band off the price ref.
    Stop/target stay None if none of these can produce direction-correct levels;
    the caller downgrades such a directional decision to HOLD. HOLD gets an entry
    (when price is known) and no stop/target.
    """
    # Price reference for orientation checks and the percentage fallback: the
    # live price if we have it, else the LLM's suggested entry.
    ref = price if price is not None else llm.get("entry")
    if price is not None:
        entry = _snap(price, tick)
    elif llm.get("entry") is not None:
        entry = _snap(llm["entry"], tick)
    else:
        entry = None

    if decision not in ("BUY", "SELL"):
        return entry, None, None

    # 1) ATR-based (primary)
    if price is not None and atr is not None and atr > 0:
        if decision == "BUY":
            raw_stop = price - ATR_STOP_MULT * atr
            raw_target = price + ATR_TARGET_MULT * atr
        else:
            raw_stop = price + ATR_STOP_MULT * atr
            raw_target = price - ATR_TARGET_MULT * atr
        return entry, _snap(raw_stop, tick), _snap(raw_target, tick)

    # 2) LLM-provided levels — only if they sit on the correct side of `ref`
    llm_stop, llm_target = llm.get("stop_loss"), llm.get("target")
    if ref is not None and _oriented(decision, ref, llm_stop, llm_target):
        return entry, _snap(llm_stop, tick), _snap(llm_target, tick)

    # 3) Percentage band off the price reference
    if ref is not None and ref > 0:
        if decision == "BUY":
            raw_stop = ref * (1.0 - FALLBACK_STOP_PCT)
            raw_target = ref * (1.0 + FALLBACK_TARGET_PCT)
        else:
            raw_stop = ref * (1.0 + FALLBACK_STOP_PCT)
            raw_target = ref * (1.0 - FALLBACK_TARGET_PCT)
        return entry, _snap(raw_stop, tick), _snap(raw_target, tick)

    # 4) Nothing usable
    return entry, None, None


def _oriented(
    decision: str, ref: float,
    stop: Optional[float], target: Optional[float],
) -> bool:
    """True if stop/target sit on the correct side of `ref` for `decision`.

    BUY  → stop below, target above.   SELL → stop above, target below.
    This is the guard the equity agent lacks (BUY targets below entry slip
    through there); keep it here so MCX never accepts a wrong-side LLM level.
    """
    if stop is None or target is None:
        return False
    if decision == "BUY":
        return stop < ref < target
    return target < ref < stop  # SELL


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
        elif line.startswith("ENTRY:"):
            v = _parse_price(line.split(":", 1)[1])
            if v is not None:
                out["entry"] = v
        elif line.startswith("STOP_LOSS:"):
            v = _parse_price(line.split(":", 1)[1])
            if v is not None:
                out["stop_loss"] = v
        elif line.startswith("TARGET:"):
            v = _parse_price(line.split(":", 1)[1])
            if v is not None:
                out["target"] = v
        elif line.startswith("REASONING:"):
            out["reasoning"] = line.split(":", 1)[1].strip()
    return out


def _parse_price(raw: str) -> Optional[float]:
    """Best-effort parse of a price field; handles commas and 'a - b' ranges."""
    tokens = (raw or "").replace(",", "").strip().split()
    if not tokens:
        return None
    token = tokens[0].split("-")[0]  # take the low end of a range like "100-110"
    try:
        return float(token)
    except ValueError:
        return None
