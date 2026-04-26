# Market Scanner Agent

## Purpose

The Market Scanner Agent continuously analyzes a large universe of stocks to identify investment opportunities and risk signals.

Unlike the Stock Research Agent which analyzes a single stock on request, the Market Scanner scans multiple stocks automatically and identifies:

• strong momentum stocks  
• undervalued companies  
• bearish signals  
• unusual market activity  

The scanner should produce a ranked list of potential opportunities.

---

# Stock Universe

The scanner must analyze a predefined stock universe.

Possible universes include:

Top 100 market cap stocks (Nifty 100)  
Nifty 50 companies  
BSE Sensex companies  
User-defined watchlists  

Example stock universe:
RELIANCE
TCS
HDFCBANK
INFY
ICICIBANK
SBIN
BHARTIARTL
ITC
HINDUNILVR
LT


The universe size should typically range between **50 and 500 stocks**.

---

# Scanner Execution Frequency

The scanner may run on a scheduled basis.

Recommended schedules:

Daily scan → after market close  
Intraday scan → every 1 hour  
Weekly scan → long-term opportunity detection  

The system should store scan results for later analysis.

---

# Scanner Pipeline

The Market Scanner must execute the following pipeline.

---

## Step 1 — Retrieve Stock Universe

Retrieve the list of stocks to analyze.

Sources may include:

• predefined watchlists  
• major indices (Nifty 50, BSE Sensex)  
• user-provided tickers  

---

## Step 2 — Retrieve Market Data

For each stock, retrieve historical market data.

Required data:

• price history (minimum 1 year)  
• trading volume  

Recommended period:
1 year for scanning
5 years for deep analysis


---

## Step 3 — Compute Technical Indicators

Compute indicators for each stock.

Required indicators:

• RSI  
• MACD  
• 50 day moving average  
• 200 day moving average  
• volume spikes  
• volatility  

Indicators help detect momentum and trend changes.

---

## Step 4 — Detect Momentum Signals

Identify stocks with strong momentum.

Momentum signals include:

• 50 MA crossing above 200 MA (Golden Cross)  
• RSI between 55 and 70  
• strong recent price growth  
• increasing trading volume  

Momentum stocks may indicate **short-term bullish opportunities**.

---

## Step 5 — Detect Oversold Opportunities

Identify stocks that may be undervalued.

Signals include:

• RSI below 30  
• recent large price drop  
• strong historical fundamentals  

Oversold stocks may represent **rebound opportunities**.

---

## Step 6 — Detect Bearish Signals

Identify stocks with potential downside risk.

Bearish indicators include:

• 50 MA crossing below 200 MA (Death Cross)  
• declining revenue or earnings  
• negative news sentiment  

These stocks should be flagged for caution.

---

## Step 7 — Fundamental Screening

The scanner must filter companies using key financial metrics.

Important screening metrics:

Revenue growth > 10%  
Profit margin positive  
Debt to equity within safe range  
Free cash flow positive  

Companies that fail basic financial health checks should receive lower rankings.

---

## Step 8 — News Sentiment Analysis

Retrieve recent news for each company.

Analyze:

• sentiment of news articles  
• major announcements  
• regulatory developments  

Sentiment categories:

Positive  
Neutral  
Negative  

Stocks with strong positive sentiment may indicate **upcoming catalysts**.

---

## Step 9 — Opportunity Scoring

Each stock must receive an opportunity score.

Score components:

Technical Momentum → 40%  
Fundamental Strength → 35%  
News Sentiment → 25%

Score range:

0 → very bearish  
10 → very bullish

---

# Opportunity Categories

Based on the score, classify stocks into categories.

### Strong Buy Candidates

Conditions:

Score ≥ 8  
Strong technical trend  
Strong fundamentals  
Positive news sentiment  

---

### Watchlist Opportunities

Conditions:

Score between 6 and 8  
Mixed signals but promising indicators.

---

### Risk Stocks

Conditions:

Score < 4  
Bearish technical signals  
Weak fundamentals or negative news.

---

# Scanner Output

The scanner must produce a ranked list of stocks.

Example output:

## Top Momentum Stocks

1. RELIANCE  
Momentum Score: 8.7  
Trend: Strong Bullish  

2. TCS  
Momentum Score: 8.2  
Trend: Bullish  

---

## Potential Value Opportunities

1. HDFCBANK  
RSI: 28 (Oversold)  
Fundamentals: Strong  

2. ITC  
Recent drop with stable fundamentals  

---

## Risk Signals

1. INFY  
Trend: Bearish  
Revenue growth declining  

---

# Storage of Scan Results

Scanner results should be stored for historical comparison.

Recommended database fields:

Stock ticker  
Scan date  
Technical score  
Fundamental score  
News sentiment score  
Final opportunity score  

Historical scan data enables:

Trend detection  
Opportunity tracking  
Backtesting strategies  

---

# Safety Rules

The Market Scanner must follow these rules:

• Never fabricate financial metrics.  
• Always rely on retrieved data sources.  
• Avoid absolute financial guarantees.  
• Clearly indicate uncertainty when data is incomplete.

---

# Expected Behavior

The Market Scanner should automatically:

1. retrieve stock universe  
2. analyze market data  
3. compute indicators  
4. screen fundamentals  
5. analyze news sentiment  
6. rank opportunities  
7. generate a structured report

The scanner helps identify potential investment opportunities across the market.