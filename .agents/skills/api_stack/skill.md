# Stock AI Research Assistant — API Stack & Workflow

This document defines the **API stack, architecture, and workflow** for building a **free AI-powered stock research assistant**. The goal is to analyze a stock or mutual fund and produce an **AI-driven buy/sell decision** using market data, fundamentals, technical indicators, and news sentiment.

---

# 1. Core Data Requirements

The application needs data from four major domains:

1. Market price data
2. Technical indicators
3. Company fundamentals
4. Financial news & sentiment
5. Macro-economic data (optional but useful)

Each of these will be provided by free APIs.

---

# 2. Recommended Free APIs

## Alpha Vantage

Best free **all-in-one stock data API**.

Free tier:

- 5 requests per minute
- 500 requests per day

Provides:

- OHLC price data
- Technical indicators
- Company fundamentals
- Earnings data
- Balance sheets
- Income statements

Example endpoints

```bash
https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=AAPL&apikey=API_KEY
```

```bash
https://www.alphavantage.co/query?function=RSI&symbol=AAPL&interval=daily&time_period=14&apikey=API_KEY
```

Pros:

- Includes technical indicators
- Includes fundamentals
- Free access

Cons:

- Rate limits

---

## Financial Modeling Prep (FMP)

Excellent **fundamental analysis API**.

Free tier:

- 250 API calls per day

Provides:

- Financial statements
- Company profiles
- Earnings data
- Financial ratios
- Discounted cash flow estimates
- Insider trading data

Example:

```bash
https://financialmodelingprep.com/api/v3/profile/AAPL
```

```bash
https://financialmodelingprep.com/api/v3/income-statement/AAPL
```

Use this API for **deep fundamental analysis**.

---

## Twelve Data

Best for **technical indicator calculations**.

Free tier:

- 800 API calls per day

Provides:

- Price history
- Technical indicators
- Forex
- Crypto

Example:

```bash
https://api.twelvedata.com/time_series?symbol=AAPL&interval=1day&apikey=API_KEY
```

---

# 3. News APIs

## NewsAPI

Free tier provides:

- Global news
- Company-specific news
- Headlines

Example:

```bash
https://newsapi.org/v2/everything?q=tesla&apiKey=API_KEY
```

Use this data for **LLM sentiment analysis**.

---

## Finnhub

A powerful financial data API.

Free tier:

- 60 requests per minute

Provides:

- Company news
- Insider trading data
- Earnings
- Analyst ratings
- Sentiment data

Example:

```bash
https://finnhub.io/api/v1/company-news?symbol=AAPL&token=API_KEY
```

---

# 4. Technical Indicators Required

Your system should analyze the following indicators:

- RSI
- MACD
- Moving Averages
- Bollinger Bands
- Volume indicators

APIs that support these:

- Alpha Vantage
- Twelve Data
- Finnhub

---

# 5. Economic Data (Optional)

Macro data helps determine market direction.

Use **FRED (Federal Reserve Economic Data)**.

Provides:

- Interest rates
- Inflation
- GDP
- Unemployment

---

# 6. Market Sentiment Sources

## StockTwits

Provides:

- Retail trader sentiment
- Trending stocks
- Message streams

Useful for detecting hype and retail sentiment.

---

# 7. Recommended API Stack

The optimal free stack:

Market Data

- Alpha Vantage

Fundamental Analysis

- Financial Modeling Prep

Technical Indicators

- Twelve Data

Financial News

- Finnhub

Macro Data

- FRED

---

# 8. Application Architecture

High-level system architecture:

```
User Input
   │
   ▼
Stock Symbol
   │
   ├── Alpha Vantage → price + indicators
   │
   ├── Financial Modeling Prep → fundamentals
   │
   ├── Finnhub → financial news
   │
   └── TwelveData → technical indicators
   │
   ▼
LLM Analysis (Gemini or other free LLM)
   │
   ▼
AI Investment Report
```

---

# 9. AI Output Example

```
Stock: NVDA

Fundamentals
Revenue growth: 34%
PE Ratio: 41

Technical Indicators
RSI: 65
MACD: Bullish crossover

News Sentiment
Positive (AI chip demand growth)

AI Recommendation
BUY
```

---

# 10. Helpful Python Libraries

Use these to reduce API usage and perform calculations locally.

```
yfinance
pandas
ta
vectorbt
```

These libraries provide:

- Technical indicators
- Backtesting
- Chart analysis
- Data manipulation

---

# 11. Suggested Workflow for the AI Agent

Step 1

User enters stock ticker.

Step 2

Fetch price data from Alpha Vantage.

Step 3

Fetch fundamentals from Financial Modeling Prep.

Step 4

Fetch technical indicators from Twelve Data.

Step 5

Fetch news articles from Finnhub.

Step 6

Perform sentiment analysis using an LLM.

Step 7

Combine all results into a structured report.

Step 8

Return AI investment recommendation.

---

# 12. Future Improvements

Potential upgrades:

- Backtesting engine
- Portfolio tracking
- Real-time alerts
- Options analysis
- Insider trading alerts
- AI risk scoring

---

# End of Document

This markdown file can be used as a **workflow or skill definition for Antigravity** to guide the development of the AI stock research system.

