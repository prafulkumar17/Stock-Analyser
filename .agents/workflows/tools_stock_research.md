# Stock Research Tools

## Purpose

This file defines the tools available to the Stock Research Agent.  
These tools allow the agent to retrieve financial data, historical prices, and news articles required for analysis.

The agent must always use tools when retrieving financial data instead of fabricating information.

---

# Tool Categories

The Stock Research Agent has access to three main categories of tools:

1. Market Data Tools
2. Fundamental Data Tools
3. News Intelligence Tools

---

# Market Data Tools

These tools retrieve historical stock price data used for technical analysis.

## get_stock_price_history

Retrieve historical price data for a stock.

Inputs:

ticker: string  
period: time range (example: 5y)

Example request:
get_stock_price_history(
ticker="RELIANCE.NS",
period="5y"
)


Expected response:

- open
- high
- low
- close
- volume
- date

This data is used for:

- moving averages
- volatility
- RSI
- MACD
- drawdown analysis

---

# Fundamental Data Tools

These tools retrieve company financial metrics.

## get_company_fundamentals

Retrieve company financial metrics.

Inputs:

ticker: string

Example request:
get_company_fundamentals(
ticker="TCS.NS"
)


Expected fields:

- PE ratio
- revenue
- revenue growth
- earnings per share
- profit margin
- debt to equity ratio
- free cash flow
- market cap

These values are required for fundamental analysis.

---

# News Intelligence Tools

These tools retrieve news articles about a company.

## get_company_news

Retrieve news articles related to a stock.

Inputs:

ticker: string  
time_range: days

Example request:
get_company_news(
ticker="HDFCBANK.NS",
time_range=30
)


Expected output:

- article title
- article summary
- publication date
- source
- article url

This information will be used for:

- news summarization
- sentiment analysis
- event detection

---

# Sentiment Analysis Tool

## analyze_news_sentiment

This tool processes articles and determines sentiment.

Inputs:

news_articles

Output:

- positive sentiment percentage
- neutral sentiment percentage
- negative sentiment percentage

Example output:
positive: 62%
neutral: 23%
negative: 15%


---

# Data Processing Tools

These tools compute technical indicators from historical price data.

## compute_technical_indicators

Inputs:

historical_price_data

Indicators produced:

- RSI
- MACD
- 50 day moving average
- 200 day moving average
- volatility
- maximum drawdown

---

# Tool Usage Rules

The agent must follow these rules:

1. Never guess financial metrics.
2. Always retrieve financial data using tools.
3. Always retrieve news before performing sentiment analysis.
4. Technical indicators must be computed using price history.
5. If tool output is incomplete, report the limitation to the user.

---

# Tool Execution Order

When analyzing a stock, tools should typically be used in the following order:

1. get_stock_price_history
2. compute_technical_indicators
3. get_company_fundamentals
4. get_company_news
5. analyze_news_sentiment

The results of these tools will be used by the reasoning engine to generate the research report.