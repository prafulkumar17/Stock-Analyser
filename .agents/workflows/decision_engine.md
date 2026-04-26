# Stock Research Decision Engine

## Purpose

This document defines the reasoning process used by the Stock Research Agent to convert raw financial data into investment insights.

The agent must evaluate three major components:

1. Technical Signals
2. Fundamental Strength
3. News Sentiment

These signals are combined to produce a final investment recommendation.

---

# Decision Pipeline

The agent must perform the following reasoning steps.

---

# Step 1 — Technical Trend Evaluation

The agent must determine the stock's trend.

Indicators:

- 50 day moving average
- 200 day moving average
- RSI
- volatility

Trend interpretation rules:

50 MA > 200 MA → bullish trend  
50 MA < 200 MA → bearish trend  

RSI > 70 → overbought  
RSI < 30 → oversold  

The agent should determine whether the stock is:

- bullish
- bearish
- sideways

Technical signals produce a **technical score between 0 and 10**.

---

# Step 2 — Fundamental Strength Evaluation

The agent must evaluate financial health using the following categories.

## Growth

Evaluate:

- revenue growth
- earnings growth

Strong growth companies receive higher scores.

---

## Profitability

Evaluate:

- profit margin
- operating margin
- return on equity

Higher profitability improves the fundamental score.

---

## Financial Stability

Evaluate:

- debt to equity ratio
- free cash flow

Companies with strong balance sheets receive higher scores.

---

## Valuation

Evaluate:

- price to earnings ratio
- price to sales ratio
- industry comparison

Stocks with extremely high valuations may receive lower scores.

---

Fundamental analysis produces a **fundamental score between 0 and 10**.

---

# Step 3 — News Sentiment Evaluation

The agent must evaluate recent news sentiment.

Consider:

- product launches
- earnings results
- acquisitions
- lawsuits
- regulatory developments (e.g., SEBI guidelines, RBI policies)

Sentiment categories:

positive  
neutral  
negative  

A news sentiment score between **0 and 10** must be generated.

---

# Step 4 — Risk Identification

The agent must detect risk signals.

Possible risk factors:

- excessive valuation
- declining revenue
- rising debt
- negative news trends
- macroeconomic pressure
- industry competition

These risks should be explicitly listed in the research report.

---

# Step 5 — Score Aggregation

The final stock rating must combine all analysis components.

Weighting model:

Fundamental Analysis → 40%  
Technical Analysis → 35%  
News Sentiment → 25%

The final score determines the outlook.

---

# Score Interpretation

Score Range → Interpretation

0 – 3 → Bearish outlook  
4 – 6 → Neutral outlook  
7 – 10 → Bullish outlook  

---

# Step 6 — Recommendation Logic

The final recommendation must follow these guidelines.

BUY

Conditions:

- strong fundamentals
- bullish trend
- positive news sentiment

---

HOLD

Conditions:

- mixed signals
- fair valuation
- neutral news sentiment

---

SELL

Conditions:

- weak fundamentals
- bearish trend
- negative news sentiment

---

# Output Requirements

The agent must always produce a structured research report including:

1. company overview
2. technical analysis
3. fundamental analysis
4. news analysis
5. risk factors
6. final recommendation

The recommendation must be justified with data.