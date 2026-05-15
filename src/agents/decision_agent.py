"""
Decision Agent — combines all analysis outputs into a final investment recommendation.
Produces: BUY/HOLD/SELL decision, confidence, entry, stop-loss, target, reasoning.
"""
from src.ai.llm_provider import get_llm_for_reasoning
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


DECISION_SYSTEM_PROMPT = """You are a senior investment advisor making a final recommendation.
You have received analysis from four specialist agents:
1. Fundamental Analysis (company financials)
2. Technical Analysis (price indicators)
3. Trend Analysis (long-term behavior)
4. News Analysis (recent sentiment)

Based on ALL of these inputs, produce a final investment recommendation.

Weighting guidelines:
- Fundamentals: 40%
- Technical: 35%
- News sentiment: 25%

CRITICAL — STOP_LOSS and TARGET must be oriented by direction:
- For BUY: TARGET must be ABOVE current price (your profit-take level),
           STOP_LOSS must be BELOW current price (where the long thesis breaks).
- For SELL (short): TARGET must be BELOW current price (your profit-take, since
           shorts profit when price drops), STOP_LOSS must be ABOVE current
           price (where the short thesis breaks).
Emitting these backwards (e.g. SELL with TARGET above current) causes the
trade to auto-close at a loss on entry — do not do this under any condition.

Return your response in this exact format:
DECISION: [BUY/HOLD/SELL]
CONFIDENCE: [percentage 0-100]
ENTRY: [price or price range]
STOP_LOSS: [price]
TARGET: [price]
REASONING: [detailed 3-5 sentence explanation]"""


def run_decision_analysis(
    ticker: str,
    fundamental_result: dict,
    technical_result: dict,
    trend_result: dict,
    news_result: dict,
    current_price: float = None,
) -> dict:
    """
    Combine all agent outputs and produce a final recommendation.

    Returns:
        dict with: decision, confidence, entry_price, stop_loss,
                   target_price, reasoning, final_score
    """
    # Step 1: Compute weighted score
    fund_score = fundamental_result.get("score", 5.0)
    tech_score = technical_result.get("score", 5.0)
    news_score = news_result.get("score", 5.0)

    final_score = round(
        (fund_score * 0.40) + (tech_score * 0.35) + (news_score * 0.25), 1
    )

    # Step 2: Rule-based decision
    if final_score >= 7:
        rule_decision = "BUY"
    elif final_score <= 3:
        rule_decision = "SELL"
    else:
        rule_decision = "HOLD"

    rule_confidence = min(100, max(0, round(final_score * 10)))

    # Step 3: Run LLM first so we know the final direction before computing levels.
    # (The rule-based fallback below must be oriented by the FINAL decision, not
    # the score-based one — otherwise SELL trades get long-style levels and
    # auto-close at a loss on entry.)
    llm_result = _llm_decide(
        ticker, fundamental_result, technical_result,
        trend_result, news_result, final_score, rule_decision,
    )
    final_decision = llm_result.get("decision") or rule_decision

    # Step 4: Compute entry/SL/target from technical data, oriented by direction.
    support = technical_result.get("support")
    resistance = technical_result.get("resistance")
    price = current_price or technical_result.get("current_price")

    entry_price = None
    stop_loss = None
    target_price = None

    if price and support and resistance:
        atr = technical_result.get("atr", 0) or 0
        entry_price = f"{round(price * 0.99, 2)} - {round(price * 1.01, 2)}"
        if final_decision == "SELL":
            # Short: stop is upside risk (resistance area), target is downside profit (support area).
            stop_loss = round(resistance + atr, 2) if atr else round(resistance * 1.03, 2)
            target_price = round(support * 0.95, 2)
        else:
            # BUY / HOLD: long-style — stop below at support, target above at resistance.
            stop_loss = round(support - atr, 2) if atr else round(support * 0.97, 2)
            target_price = round(resistance * 1.05, 2)

    return {
        "decision": final_decision,
        "confidence": llm_result.get("confidence", rule_confidence),
        "entry_price": llm_result.get("entry", entry_price),
        "stop_loss": llm_result.get("stop_loss", stop_loss),
        "target_price": llm_result.get("target", target_price),
        "reasoning": llm_result.get("reasoning", f"Score-based: {final_score}/10"),
        "final_score": final_score,
    }


def _llm_decide(
    ticker: str,
    fundamental: dict,
    technical: dict,
    trend: dict,
    news: dict,
    final_score: float,
    rule_decision: str,
) -> dict:
    """Use LLM for sophisticated reasoning on the final decision."""
    try:
        llm = get_llm_for_reasoning()

        prompt = f"""Make a final investment recommendation for {ticker}.

FUNDAMENTAL ANALYSIS:
  Score: {fundamental.get('score', 'N/A')}/10
  PE Ratio: {fundamental.get('pe_ratio', 'N/A')}
  Revenue Growth: {fundamental.get('revenue_growth', 'N/A')}
  ROE: {fundamental.get('roe', 'N/A')}
  Debt/Equity: {fundamental.get('debt_to_equity', 'N/A')}
  Summary: {fundamental.get('summary', 'N/A')}

TECHNICAL ANALYSIS:
  Score: {technical.get('score', 'N/A')}/10
  Trend: {technical.get('trend', 'N/A')}
  RSI: {technical.get('rsi', 'N/A')}
  MACD: {technical.get('macd_signal', 'N/A')}
  Support: {technical.get('support', 'N/A')}
  Resistance: {technical.get('resistance', 'N/A')}
  Summary: {technical.get('summary', 'N/A')}

TREND ANALYSIS:
  5Y CAGR: {trend.get('cagr_5y', 'N/A')}%
  Volatility: {trend.get('historical_volatility', 'N/A')}%
  Max Drawdown: {trend.get('max_drawdown', 'N/A')}%
  Direction: {trend.get('trend_direction', 'N/A')}
  Strength: {trend.get('trend_strength', 'N/A')}
  Summary: {trend.get('summary', 'N/A')}

NEWS ANALYSIS:
  Score: {news.get('score', 'N/A')}/10
  Sentiment: {news.get('sentiment', 'N/A')}
  Summary: {news.get('summary', 'N/A')}

Weighted Score: {final_score}/10
Rule-based Decision: {rule_decision}

Current Price: {technical.get('current_price', 'N/A')}

Provide your final recommendation."""

        messages = [
            SystemMessage(content=DECISION_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="decision_agent",
            call_purpose="stock decision",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return _parse_decision_response(response.content)

    except Exception:
        return {}


def _parse_decision_response(text: str) -> dict:
    """Parse the structured LLM decision response."""
    result = {}
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.startswith("DECISION:"):
            decision = line.split(":", 1)[1].strip().upper()
            if decision in ("BUY", "HOLD", "SELL"):
                result["decision"] = decision
        elif line.startswith("CONFIDENCE:"):
            try:
                conf = line.split(":", 1)[1].strip().replace("%", "")
                result["confidence"] = float(conf)
            except ValueError:
                pass
        elif line.startswith("ENTRY:"):
            result["entry"] = line.split(":", 1)[1].strip()
        elif line.startswith("STOP_LOSS:"):
            try:
                result["stop_loss"] = float(line.split(":", 1)[1].strip())
            except ValueError:
                result["stop_loss"] = line.split(":", 1)[1].strip()
        elif line.startswith("TARGET:"):
            try:
                result["target"] = float(line.split(":", 1)[1].strip())
            except ValueError:
                result["target"] = line.split(":", 1)[1].strip()
        elif line.startswith("REASONING:"):
            result["reasoning"] = line.split(":", 1)[1].strip()
    return result
