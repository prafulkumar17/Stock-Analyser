# Skill: Stock Research AI (Free-Stack Architecture)

## Purpose

This skill provides guidance for building a **Stock Research AI application** that analyzes stocks and mutual funds using:

* Market fundamentals
* Technical indicators
* Historical trend analysis
* Real-time financial news
* AI-based buy/sell insights

The system must rely on **free APIs and free LLMs only**.

---

# System Goal

The final system should allow a user to input a stock ticker or company name and receive:

* Fundamental analysis
* Technical indicator analysis
* 5-year trend visualization
* Relevant news affecting the stock
* AI-generated reasoning on whether the stock is a potential buy or sell

---

# Core Architecture

```
User Query
   │
   ▼
Frontend (Next.js)
   │
   ▼
FastAPI Backend
   │
   ├── Stock Data Service
   ├── Technical Analysis Service
   ├── News Analysis Service
   └── AI Decision Agent
           │
           ▼
       LLM Reasoning
           │
           ▼
    Buy/Sell Recommendation
```

---

# Recommended Technology Stack

## Backend

Language:

```
Python
```

Framework:

```
FastAPI
```

Server:

```
Uvicorn
```

Why:

* excellent async support
* easy API development
* strong ecosystem for financial data and AI

---

# AI Framework

Use:

```
LangGraph
LangChain
```

Purpose:

* orchestrate agent workflows
* combine tools with reasoning
* perform structured stock analysis

Example reasoning flow:

```
User Input
   │
   ▼
Stock Agent
   │
   ├── Fetch Fundamentals
   ├── Compute Indicators
   ├── Retrieve News
   └── Analyze Trend
   │
   ▼
LLM Decision
```

---

# Free LLM Strategy

The system must use **free LLM APIs or local models**.

## Primary Model

Gemini API

Model:

```
gemini-1.5-flash
```

Benefits:

* large context window
* strong reasoning
* free tier available
* fast inference

Use it for:

* financial reasoning
* summarizing news
* generating buy/sell explanations

---

## Secondary / Backup Model

DeepSeek

Models:

```
deepseek-r1
deepseek-v3
```

Access options:

* Groq API
* Ollama local runtime

Purpose:

* reasoning-heavy analysis
* fallback model
* deeper explanations

---

## Optional Local Models

Using:

```
Ollama
```

Models:

```
llama3
mistral
deepseek-r1
```

Advantages:

* fully free
* private
* no API cost

Tradeoff:

* slower inference
* requires local compute resources

---

# Market Data APIs (Free)

## Historical Market Data

Use:

```
yfinance
```

Capabilities:

* historical prices
* volume
* dividends
* splits

Example:

```python
import yfinance as yf

stock = yf.Ticker("AAPL")
hist = stock.history(period="5y")
```

---

## Fundamentals API

Use:

```
Alpha Vantage
```

Provides:

* earnings
* balance sheet
* cash flow
* company overview
* technical indicators

---

## Financial News

Recommended APIs:

```
Finnhub
NewsAPI
```

Use news headlines to determine market sentiment.

---

# Technical Analysis

Library:

```
pandas-ta
```

Indicators to compute:

* RSI
* MACD
* Moving Averages
* Bollinger Bands
* Support / Resistance

Example:

```python
import pandas_ta as ta

df["rsi"] = ta.rsi(df["Close"])
df["macd"] = ta.macd(df["Close"])
```

---

# Chart Visualization

Recommended libraries:

```
Plotly
TradingView Lightweight Charts
```

Plot:

* candlestick charts
* indicator overlays
* volume analysis

---

# Databases

Two database types are required.

---

## SQL Database

Use:

```
PostgreSQL
```

Purpose:

* store historical stock data
* store computed indicators
* store user queries
* store analysis results

ORM:

```
SQLAlchemy
```

Free hosting options:

```
Supabase
Neon
```

---

## Vector Database

Use:

```
ChromaDB
```

Purpose:

* store embeddings of financial news
* semantic search of relevant articles
* context retrieval for AI reasoning

Embedding models:

```
sentence-transformers
```

---

# Data Pipeline / Background Jobs

Use a scheduler to update market data periodically.

Options:

```
APScheduler
Celery + Redis
```

Suggested jobs:

```
Update stock data every hour
Fetch news every 10 minutes
Recalculate indicators
```

---

# Frontend

Recommended stack:

```
Next.js
React
Tailwind CSS
ShadCN UI
```

Frontend features:

* stock search
* chart visualization
* AI analysis panel
* news feed
* buy/sell insights

---

# Deployment

Free hosting options:

Backend:

```
Railway
Render
Fly.io
```

Frontend:

```
Vercel
```

Database:

```
Supabase (Postgres free tier)
```

Vector DB:

```
Local ChromaDB
```

---

# Example Project Structure

```
stock-ai/
│
├── backend/
│   ├── api/
│   │   ├── stock_routes.py
│   │   ├── analysis_routes.py
│   │
│   ├── services/
│   │   ├── market_data_service.py
│   │   ├── technical_analysis.py
│   │   ├── news_service.py
│   │
│   ├── agents/
│   │   └── stock_analysis_agent.py
│   │
│   ├── db/
│   │   ├── models.py
│   │   └── database.py
│   │
│   └── main.py
│
├── frontend/
│
└── workflows/
```

---

# AI Decision Logic

The AI agent should analyze multiple signals before producing a recommendation.

Example input to the LLM:

```
Stock: Tesla

Indicators:
RSI: 28
MACD: Bullish crossover
Trend: Upward 5-year trend

Recent News:
Tesla beats earnings expectations
EV demand increasing globally

Question:
Should this stock be considered a buy, hold, or sell?
Explain reasoning.
```

Expected output:

```
Recommendation: Buy

Reasoning:
Oversold RSI combined with bullish MACD indicates potential upward momentum. Positive earnings news strengthens investor sentiment.
```

---

# Advanced Feature (Recommended)

Market Scanner Agent.

Example query:

```
Find stocks with:
RSI < 30
MACD bullish crossover
positive news sentiment
```

This enables discovering opportunities automatically.

---

# Required Python Libraries

```
fastapi
uvicorn
langchain
langgraph
yfinance
pandas
pandas-ta
plotly
sqlalchemy
psycopg2
chromadb
sentence-transformers
newsapi-python
python-dotenv
apscheduler
google-generativeai
groq
ollama
```

---

# Design Principles

* Use **free services wherever possible**
* Keep AI reasoning **modular and tool-based**
* Separate **data retrieval from AI reasoning**
* Cache frequently used data
* Maintain reproducible analysis pipelines

---

# Expected Outcome

A personal AI-powered stock research system capable of:

* analyzing stocks in seconds
* explaining reasoning behind decisions
* combining technical, fundamental, and news signals
* assisting investment decision-making
* operating entirely on free tools and APIs
