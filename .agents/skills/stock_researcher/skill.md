# Skill: AI Stock Researcher

## Skill Purpose

This skill enables an AI agent system to perform complete **stock and mutual fund research** using free APIs and open-source tools.

The system should analyze:

- Company fundamentals
- Technical indicators
- Long-term chart trends
- Recent financial news
- Market sentiment

The system then produces a **buy / hold / sell recommendation** with reasoning.

The design should support **agent orchestration** and **modular analysis pipelines**.

This skill is intended to be used by AI coding agents inside Antigravity to automatically generate modules for a stock research application.

---

# System Objective

When a user enters a stock or mutual fund name, the system should automatically perform a full research workflow.

Example input:

Analyze: TCS

Expected output:

Stock: TCS

Fundamental Score: 8.2 / 10  
Technical Trend: Bullish  
News Sentiment: Neutral-Positive  

Recommendation: BUY  

Suggested Entry: 3650 - 3700  
Stop Loss: 3450  
Target: 4200  

Confidence Score: 72%

---

# High-Level Architecture

The system follows an **agent-based architecture**.

User Input  
↓  
Orchestrator Agent  
↓  
---------------------------------  
Fundamental Analysis Agent  
Technical Analysis Agent  
Trend Analysis Agent  
News Analysis Agent  
---------------------------------  
↓  
Decision Agent  
↓  
Final Investment Recommendation

Each agent specializes in a different type of financial analysis.

---

# Core Agents

## Orchestrator Agent

Responsibilities:

- Accept user query
- Resolve stock ticker
- Coordinate all agents
- Collect analysis results
- Return final structured report

Inputs:

- Stock name
- Ticker symbol
- Mutual fund name

Outputs:

Structured analysis object containing results from all agents.

---

# Fundamental Analysis Agent

Evaluates the **financial strength of the company**.

Metrics to analyze:

Revenue growth  
Net profit growth  
PE ratio  
ROE (Return on Equity)  
Debt to equity ratio  
Promoter holding  
Institutional holding  
Free cash flow  
Operating margin  

The agent should compute a **fundamental score from 0–10**.

Example output:

Fundamental Score: 8.1

Strong revenue growth  
Healthy ROE  
Low debt levels  
Stable institutional investment

---

# Technical Analysis Agent

Evaluates price behavior and trading indicators.

Indicators to compute:

RSI (14 period)  
MACD  
SMA 50  
SMA 200  
Bollinger Bands  
Volume trend  
ATR (Average True Range)

Example output:

Technical Trend: Bullish

RSI: 62  
MACD: Bullish crossover  
Price above 50 and 200 DMA  

Support: 3470  
Resistance: 3890

Recommended libraries:

pandas  
numpy  
pandas-ta  

---

# Trend Analysis Agent

Analyzes **long-term market structure**.

Metrics:

5 year CAGR  
Historical volatility  
Major drawdowns  
Long-term trend direction  
Trend strength

Example output:

5 Year CAGR: 18.2%

Stock has strong long-term uptrend.  
Average correction cycle occurs every 12–14 months.  
Currently near mid-trend support.

---

# News Analysis Agent

Responsible for analyzing recent financial news.

Steps:

1. Fetch recent news articles
2. Extract important events
3. Summarize news
4. Determine sentiment
5. Identify catalysts

Example output:

Positive News

TCS wins large enterprise contract  
IT sector demand increasing

Negative News

Concerns about global recession

Sentiment: Mildly Bullish

---

# Decision Agent

The decision agent combines outputs from all analysis agents.

Inputs:

Fundamental score  
Technical signals  
Trend analysis  
News sentiment  

Output:

Buy / Hold / Sell decision  
Confidence score  
Suggested entry  
Stop loss  
Target price  
Reasoning

Example output:

Decision: BUY

Confidence: 72%

Reason:

Strong fundamentals  
Bullish technical setup  
Neutral-positive news sentiment

Entry: 3650 - 3700  
Stop Loss: 3450  
Target: 4200

---

# Data Sources (Free APIs Only)

The system must use only free data sources.

Market Data API

Alpha Vantage  
https://www.alphavantage.co/

Provides:

Historical prices  
Indicators  
Company fundamentals

---

Alternative Market API

TwelveData  
https://twelvedata.com/

Provides:

Real-time prices  
Historical price series  
Technical indicators

---

Fundamental Data

Financial Modeling Prep  
https://financialmodelingprep.com/

Provides:

Income statements  
Balance sheets  
Financial ratios  
Growth metrics

---

News API

NewsAPI  
https://newsapi.org/

Example request:

https://newsapi.org/v2/everything?q=TCS stock

---

Mutual Fund Data

MF API  
https://api.mfapi.in/

Example:

https://api.mfapi.in/mf/119551

---

# Technology Stack

The system must rely only on free and open-source tools.

Backend

Python  
FastAPI  

AI Orchestration

LangGraph  
LangChain  

Data Processing

pandas  
numpy  
pandas-ta  

Vector Database

ChromaDB

Relational Database

PostgreSQL

---

# Recommended Project Folder Structure

stock_ai/

agents/
fundamental_agent.py  
technical_agent.py  
trend_agent.py  
news_agent.py  
decision_agent.py  

services/
market_data_service.py  
news_service.py  
fundamentals_service.py  

analysis/
technical_indicators.py  
trend_analysis.py  

rag/
vector_store.py  
embeddings.py  

api/
analyze_stock.py  

main.py

---

# System Workflow

Step 1  
User provides a stock or mutual fund name.

Step 2  
System resolves ticker symbol.

Step 3  
Historical price data is fetched.

Step 4  
Technical indicators are calculated.

Step 5  
Fundamental financial data is retrieved.

Step 6  
Latest news is fetched.

Step 7  
All agents perform analysis.

Step 8  
Decision agent produces recommendation.

---

# Example Agent Prompt

Analyze the stock TCS.

Perform:

1. Fundamental analysis  
2. Technical indicator evaluation  
3. 5 year trend analysis  
4. Recent news sentiment analysis  

Return a structured recommendation containing:

Buy / Hold / Sell decision  
Entry price  
Stop loss  
Target  
Confidence score  
Reasoning

---

# Coding Guidelines

All generated code should follow these principles.

Modular architecture  
Async API calls  
Clear separation between services and agents  
Reusable analysis utilities  
Pydantic models for structured outputs  
Proper logging and error handling  

---

# Future Enhancements

Portfolio Analyzer

Analyze a user portfolio.  
Calculate diversification.  
Detect sector exposure.  
Recommend rebalancing.

---

Market Scanner

Scan market for opportunities.

Example filters:

RSI below 35  
Revenue growth above 10%  
Low debt ratio

Return list of potential buy candidates.

---

AI Portfolio Monitor

Continuously monitor holdings.

Detect:

Technical breakdowns  
Bearish news sentiment  
Trend reversals

Send sell alerts when conditions trigger.

---

# End Skill