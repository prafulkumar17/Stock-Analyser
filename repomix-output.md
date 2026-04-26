This file is a merged representation of a subset of the codebase, containing files not matching ignore patterns, combined into a single document by Repomix.

# File Summary

## Purpose
This file contains a packed representation of a subset of the repository's contents that is considered the most important context.
It is designed to be easily consumable by AI systems for analysis, code review,
or other automated processes.

## File Format
The content is organized as follows:
1. This summary section
2. Repository information
3. Directory structure
4. Repository files (if enabled)
5. Multiple file entries, each consisting of:
  a. A header with the file path (## File: path/to/file)
  b. The full contents of the file in a code block

## Usage Guidelines
- This file should be treated as read-only. Any changes should be made to the
  original repository files, not this packed version.
- When processing this file, use the file path to distinguish
  between different files in the repository.
- Be aware that this file may contain sensitive information. Handle it with
  the same level of security as you would the original repository.

## Notes
- Some files may have been excluded based on .gitignore rules and Repomix's configuration
- Binary files are not included in this packed representation. Please refer to the Repository Structure section for a complete list of file paths, including binary files
- Files matching these patterns are excluded: stockEnv/**, test.db, .claude/**, .agents/**, frontend/node_modules/**, **/__pycache__/**, **/*.svg, frontend/public/**, frontend/src/assets/**
- Files matching patterns in .gitignore are excluded
- Files matching default ignore patterns are excluded
- Files are sorted by Git change count (files with more changes are at the bottom)

# Directory Structure
```
.gitignore
frontend/.gitignore
frontend/eslint.config.js
frontend/index.html
frontend/package.json
frontend/README.md
frontend/src/App.css
frontend/src/App.jsx
frontend/src/index.css
frontend/src/main.jsx
frontend/vite.config.js
requirements.txt
src/__init__.py
src/agents/__init__.py
src/agents/decision_agent.py
src/agents/fundamental_agent.py
src/agents/market_scanner.py
src/agents/news_agent.py
src/agents/orchestrator.py
src/agents/research_agent.py
src/agents/technical_agent.py
src/agents/trend_agent.py
src/ai/__init__.py
src/ai/llm_provider.py
src/analysis/__init__.py
src/analysis/technical_indicators.py
src/analysis/trend_analysis.py
src/api/__init__.py
src/api/analysis_routes.py
src/api/stock_routes.py
src/data/__init__.py
src/data/database.py
src/data/schemas.py
src/data/vector_store.py
src/main.py
src/services/__init__.py
src/services/fundamentals_service.py
src/services/market_data_service.py
src/services/moneycontrol_service.py
src/services/news_service.py
src/utils/__init__.py
tests/__init__.py
```

# Files

## File: .gitignore
```
venv/
stockEnv/
__pycache__/
*.pyc
.env

# Database
*.db
*.sqlite3

# Vector store artifacts
faiss_index.bin
faiss_metadata.pkl
chroma_data/

# IDE
.vscode/
.idea/

# OS
Thumbs.db
.DS_Store
```

## File: frontend/.gitignore
```
# Logs
logs
*.log
npm-debug.log*
yarn-debug.log*
yarn-error.log*
pnpm-debug.log*
lerna-debug.log*

node_modules
dist
dist-ssr
*.local

# Editor directories and files
.vscode/*
!.vscode/extensions.json
.idea
.DS_Store
*.suo
*.ntvs*
*.njsproj
*.sln
*.sw?
```

## File: frontend/eslint.config.js
```javascript
import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{js,jsx}'],
    extends: [
      js.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      globals: globals.browser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
  },
])
```

## File: frontend/index.html
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>frontend</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.jsx"></script>
  </body>
</html>
```

## File: frontend/package.json
```json
{
  "name": "frontend",
  "private": true,
  "version": "0.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "lint": "eslint .",
    "preview": "vite preview"
  },
  "dependencies": {
    "axios": "^1.15.2",
    "lucide-react": "^1.11.0",
    "react": "^19.2.5",
    "react-dom": "^19.2.5"
  },
  "devDependencies": {
    "@eslint/js": "^10.0.1",
    "@types/react": "^19.2.14",
    "@types/react-dom": "^19.2.3",
    "@vitejs/plugin-react": "^6.0.1",
    "eslint": "^10.2.1",
    "eslint-plugin-react-hooks": "^7.1.1",
    "eslint-plugin-react-refresh": "^0.5.2",
    "globals": "^17.5.0",
    "vite": "^8.0.10"
  }
}
```

## File: frontend/README.md
```markdown
# React + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend using TypeScript with type-aware lint rules enabled. Check out the [TS template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react-ts) for information on how to integrate TypeScript and [`typescript-eslint`](https://typescript-eslint.io) in your project.
```

## File: frontend/src/App.css
```css
.app-container {
  max-width: 1000px;
  margin: 0 auto;
  padding: 3rem 1.5rem;
  width: 100vw;
}

.app-header {
  text-align: center;
  margin-bottom: 3rem;
}

.logo-container {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.75rem;
  margin-bottom: 0.5rem;
}

.app-header h1 {
  font-size: 2.5rem;
  letter-spacing: -0.05em;
  background: linear-gradient(to right, #60a5fa, #3b82f6);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  margin: 0;
}

.app-header p {
  font-size: 1.1rem;
  opacity: 0.8;
}

/* Search Form */
.search-form {
  display: flex;
  max-width: 600px;
  margin: 2rem auto 0;
  padding: 0.5rem;
  gap: 0.5rem;
  border-radius: 9999px;
}

.search-input-wrapper {
  flex: 1;
  display: flex;
  align-items: center;
  background: rgba(15, 23, 42, 0.4);
  border-radius: 9999px;
  padding: 0 1.25rem;
}

.search-icon {
  color: var(--text-secondary);
}

.search-input {
  flex: 1;
  background: transparent;
  border: none;
  padding: 1rem;
  color: var(--text-primary);
  font-size: 1rem;
  outline: none;
}

.search-input::placeholder {
  color: var(--text-secondary);
  opacity: 0.6;
}

.search-btn {
  background: var(--accent-primary);
  color: white;
  border: none;
  border-radius: 9999px;
  padding: 0 2rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
  display: flex;
  align-items: center;
  justify-content: center;
}

.search-btn:hover:not(:disabled) {
  background: var(--accent-hover);
  transform: scale(1.02);
  box-shadow: 0 0 15px rgba(59, 130, 246, 0.4);
}

.search-btn:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}

/* Loading State */
.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  margin: 4rem 0;
  gap: 1.5rem;
}

.pulse-circle {
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: rgba(59, 130, 246, 0.2);
  animation: pulse-glow 2s infinite;
  display: flex;
  align-items: center;
  justify-content: center;
}

.pulse-circle::after {
  content: '';
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--accent-primary);
}

/* Error */
.error-message {
  display: flex;
  align-items: center;
  gap: 1rem;
  margin-top: 2rem;
  border-color: rgba(239, 68, 68, 0.3);
  background: rgba(239, 68, 68, 0.05);
}

.error-message p {
  margin: 0;
  color: var(--danger);
}

/* Dashboard Layout */
.dashboard {
  display: flex;
  flex-direction: column;
  gap: 1.5rem;
}

/* Hero Section */
.hero-section {
  display: flex;
  flex-direction: column;
  gap: 1.5rem;
}

.company-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  border-bottom: 1px solid var(--glass-border);
  padding-bottom: 1.5rem;
}

.ticker {
  font-size: 2rem;
  letter-spacing: -0.02em;
}

.company-name {
  color: var(--text-secondary);
  font-size: 0.95rem;
}

.price-tag {
  text-align: right;
}

.currency {
  font-size: 1rem;
  color: var(--text-secondary);
  margin-right: 0.25rem;
}

.price {
  font-size: 2rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.decision-banner {
  text-align: center;
  padding: 1rem 0;
}

.decision-wrapper {
  display: inline-flex;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 1rem;
}

.decision-wrapper h1 {
  font-size: 3rem;
  margin: 0;
  letter-spacing: -1px;
}

.reasoning {
  font-size: 1.1rem;
  line-height: 1.6;
  max-width: 800px;
  margin: 0 auto 2rem;
}

.trade-levels {
  display: flex;
  justify-content: center;
  gap: 3rem;
  background: rgba(0, 0, 0, 0.2);
  padding: 1.25rem;
  border-radius: 12px;
  max-width: 600px;
  margin: 0 auto;
}

.level {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.25rem;
}

.level label {
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--text-secondary);
}

.level span {
  font-size: 1.25rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

/* Metrics Grid */
.metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 1.5rem;
}

.metric-card {
  display: flex;
  flex-direction: column;
}

.card-header {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 1rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  padding-bottom: 0.75rem;
}

.card-header h3 {
  margin: 0;
  font-size: 1.1rem;
}

.metric-score {
  font-size: 1.5rem;
  font-weight: 600;
  margin-bottom: 1.5rem;
  color: var(--text-primary);
}

.stats-list {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}

.stat {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.stat label {
  color: var(--text-secondary);
}

.stat span {
  font-weight: 500;
}

.news-summary {
  font-size: 0.95rem;
  line-height: 1.6;
}

/* Deep Dive Research */
.research-section {
  border-left: 4px solid var(--success);
}

.markdown-content {
  margin-bottom: 2rem;
  line-height: 1.6;
}

.developments-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 2rem;
}

.dev-column h4 {
  color: var(--text-secondary);
  text-transform: uppercase;
  font-size: 0.85rem;
  letter-spacing: 1px;
}

.dev-column ul {
  padding-left: 1.25rem;
  margin: 0;
  color: var(--text-primary);
}

.dev-column li {
  margin-bottom: 0.5rem;
  line-height: 1.5;
}

.risks-list li {
  color: rgba(239, 68, 68, 0.9);
}

@media (max-width: 768px) {
  .developments-grid {
    grid-template-columns: 1fr;
  }
  .trade-levels {
    flex-wrap: wrap;
    gap: 1.5rem;
  }
}
```

## File: frontend/src/App.jsx
```javascript
import { useState } from 'react';
import axios from 'axios';
import { Search, Loader2, TrendingUp, TrendingDown, Minus, ShieldAlert, BarChart3, Newspaper, BrainCircuit } from 'lucide-react';
import './App.css';

// Base API URL
const API_BASE = 'http://127.0.0.1:8000';

function App() {
  const [ticker, setTicker] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [report, setReport] = useState(null);

  const analyzeStock = async (e) => {
    e.preventDefault();
    if (!ticker.trim()) return;

    setLoading(true);
    setError(null);
    setReport(null);

    try {
      const response = await axios.post(`${API_BASE}/stock/analyze/${ticker.trim().toUpperCase()}`);
      setReport(response.data);
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to fetch analysis. Ensure backend is running.');
    } finally {
      setLoading(false);
    }
  };

  const getDecisionColor = (decision) => {
    if (decision === 'BUY') return 'var(--success)';
    if (decision === 'SELL') return 'var(--danger)';
    return 'var(--warning)';
  };

  const getDecisionIcon = (decision) => {
    if (decision === 'BUY') return <TrendingUp size={24} color="var(--success)" />;
    if (decision === 'SELL') return <TrendingDown size={24} color="var(--danger)" />;
    return <Minus size={24} color="var(--warning)" />;
  };

  return (
    <div className="app-container">
      <header className="app-header animate-fade-in">
        <div className="logo-container">
          <BrainCircuit size={32} color="var(--accent-primary)" />
          <h1>Stock Research AI</h1>
        </div>
        <p>Premium AI-Powered Market Intelligence</p>

        <form onSubmit={analyzeStock} className="search-form glass-card">
          <div className="search-input-wrapper">
            <Search className="search-icon" size={20} />
            <input
              type="text"
              placeholder="Enter Ticker (e.g. TCS.NS, AAPL)"
              value={ticker}
              onChange={(e) => setTicker(e.target.value)}
              className="search-input"
            />
          </div>
          <button type="submit" className="search-btn" disabled={loading || !ticker}>
            {loading ? <Loader2 className="animate-spin" size={20} /> : 'Analyze'}
          </button>
        </form>
      </header>

      {error && (
        <div className="error-message glass-card animate-fade-in">
          <ShieldAlert color="var(--danger)" />
          <p>{error}</p>
        </div>
      )}

      {loading && (
        <div className="loading-state animate-fade-in">
          <div className="pulse-circle"></div>
          <p>Running comprehensive market analysis...</p>
        </div>
      )}

      {report && !loading && (
        <main className="dashboard animate-fade-in" style={{ animationDelay: '0.2s' }}>

          {/* Top Section: Hero Decision */}
          <section className="glass-card hero-section" style={{ borderTop: `4px solid ${getDecisionColor(report.decision.decision)}` }}>
            <div className="company-header">
              <div>
                <h2 className="ticker">{report.company_info.ticker}</h2>
                <span className="company-name">{report.company_info.name} • {report.company_info.sector}</span>
              </div>
              <div className="price-tag">
                <span className="currency">{report.company_info.currency}</span>
                <span className="price">{report.company_info.current_price?.toLocaleString() || '--'}</span>
              </div>
            </div>

            <div className="decision-banner">
              <div className="decision-wrapper">
                {getDecisionIcon(report.decision.decision)}
                <h1 style={{ color: getDecisionColor(report.decision.decision) }}>
                  {report.decision.decision}
                </h1>
              </div>
              <p className="reasoning">{report.decision.reasoning}</p>
              <div className="trade-levels">
                <div className="level">
                  <label>Entry</label>
                  <span>{report.decision.entry_price || '--'}</span>
                </div>
                <div className="level">
                  <label>Target</label>
                  <span style={{ color: 'var(--success)' }}>{report.decision.target_price || '--'}</span>
                </div>
                <div className="level">
                  <label>Stop Loss</label>
                  <span style={{ color: 'var(--danger)' }}>{report.decision.stop_loss || '--'}</span>
                </div>
              </div>
            </div>
          </section>

          {/* Grid Layout for Metrics */}
          <div className="metrics-grid">

            {/* Fundamental */}
            <section className="glass-card metric-card">
              <div className="card-header">
                <BarChart3 size={20} color="var(--accent-primary)" />
                <h3>Fundamentals</h3>
              </div>
              <div className="metric-score">Score: {report.fundamental.score.toFixed(1)}/10</div>
              <div className="stats-list">
                <div className="stat"><label>P/E Ratio</label><span>{report.fundamental.pe_ratio?.toFixed(2) || 'N/A'}</span></div>
                <div className="stat"><label>ROE</label><span>{((report.fundamental.roe || 0) * 100).toFixed(2)}%</span></div>
                <div className="stat"><label>Debt/Eq</label><span>{report.fundamental.debt_equity?.toFixed(2) || 'N/A'}</span></div>
              </div>
            </section>

            {/* Technical */}
            <section className="glass-card metric-card">
              <div className="card-header">
                <TrendingUp size={20} color="var(--accent-primary)" />
                <h3>Technical</h3>
              </div>
              <div className="metric-score">Score: {report.technical.score.toFixed(1)}/10</div>
              <div className="stats-list">
                <div className="stat"><label>RSI</label><span>{report.technical.rsi?.toFixed(2)}</span></div>
                <div className="stat"><label>Trend</label><span>{report.technical.trend}</span></div>
                <div className="stat"><label>MACD</label><span>{report.technical.macd_signal}</span></div>
              </div>
            </section>

            {/* News Sentiment */}
            <section className="glass-card metric-card">
              <div className="card-header">
                <Newspaper size={20} color="var(--accent-primary)" />
                <h3>News Sentiment</h3>
              </div>
              <div className="metric-score">Score: {report.news.sentiment_score.toFixed(1)}/10</div>
              <p className="news-summary">{report.news.summary}</p>
            </section>
          </div>

          {/* Complete Deep Dive Research (If available) */}
          {report.research && (
            <section className="glass-card research-section animate-fade-in" style={{ animationDelay: '0.4s' }}>
              <div className="card-header">
                <BrainCircuit size={20} color="var(--success)" />
                <h3>Deep Dive Research (Moneycontrol)</h3>
              </div>
              <div className="markdown-content">
                <p>{report.research.research_summary}</p>
              </div>

              <div className="developments-grid">
                {report.research.key_developments?.length > 0 && (
                  <div className="dev-column">
                    <h4>Key Developments</h4>
                    <ul>
                      {report.research.key_developments.map((d, i) => <li key={i}>{d}</li>)}
                    </ul>
                  </div>
                )}
                {report.research.risks?.length > 0 && (
                  <div className="dev-column">
                    <h4>Identified Risks</h4>
                    <ul className="risks-list">
                      {report.research.risks.map((r, i) => <li key={i}>{r}</li>)}
                    </ul>
                  </div>
                )}
              </div>
            </section>
          )}

        </main>
      )}
    </div>
  );
}

export default App;
```

## File: frontend/src/index.css
```css
:root {
  font-family: 'Inter', system-ui, Avenir, Helvetica, Arial, sans-serif;
  line-height: 1.5;
  font-weight: 400;

  color-scheme: light dark;
  --bg-color: #0b0f19;
  --bg-secondary: #1a1f2e;
  --text-primary: #f8fafc;
  --text-secondary: #94a3b8;
  
  --accent-primary: #3b82f6;
  --accent-hover: #2563eb;
  
  --success: #10b981;
  --warning: #f59e0b;
  --danger: #ef4444;
  
  --glass-bg: rgba(26, 31, 46, 0.6);
  --glass-border: rgba(255, 255, 255, 0.08);
  --glass-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);

  font-synthesis: none;
  text-rendering: optimizeLegibility;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

body {
  margin: 0;
  display: flex;
  min-height: 100vh;
  min-width: 100vw;
  background-color: var(--bg-color);
  color: var(--text-primary);
  background-image: 
    radial-gradient(circle at 15% 50%, rgba(59, 130, 246, 0.15), transparent 25%),
    radial-gradient(circle at 85% 30%, rgba(16, 185, 129, 0.15), transparent 25%);
  background-attachment: fixed;
}

* {
  box-sizing: border-box;
}

h1, h2, h3, h4, h5, h6 {
  margin: 0 0 1rem 0;
  color: var(--text-primary);
}

p {
  margin: 0 0 1rem 0;
  color: var(--text-secondary);
}

.glass-card {
  background: var(--glass-bg);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border: 1px solid var(--glass-border);
  border-radius: 16px;
  box-shadow: var(--glass-shadow);
  padding: 1.5rem;
  transition: transform 0.3s ease, border-color 0.3s ease;
}

.glass-card:hover {
  transform: translateY(-2px);
  border-color: rgba(255, 255, 255, 0.15);
}

/* Animations */
@keyframes fadeIn {
  from { opacity: 0; transform: translateY(10px); }
  to { opacity: 1; transform: translateY(0); }
}

.animate-fade-in {
  animation: fadeIn 0.5s ease forwards;
}

@keyframes pulse-glow {
  0% { box-shadow: 0 0 0 0 rgba(59, 130, 246, 0.4); }
  70% { box-shadow: 0 0 0 10px rgba(59, 130, 246, 0); }
  100% { box-shadow: 0 0 0 0 rgba(59, 130, 246, 0); }
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.animate-spin {
  animation: spin 1s linear infinite;
}

/* Scrollbar */
::-webkit-scrollbar {
  width: 8px;
}
::-webkit-scrollbar-track {
  background: var(--bg-color);
}
::-webkit-scrollbar-thumb {
  background: var(--bg-secondary);
  border-radius: 4px;
}
::-webkit-scrollbar-thumb:hover {
  background: var(--accent-primary);
}
```

## File: frontend/src/main.jsx
```javascript
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
```

## File: frontend/vite.config.js
```javascript
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
})
```

## File: requirements.txt
```
# Core Framework
fastapi
uvicorn[standard]

# AI / LLM
langchain
langgraph
langchain-google-genai
langchain-community
google-generativeai

# Market Data
yfinance

# Data Processing
pandas
numpy
pandas-ta

# Visualization
plotly

# Database
sqlalchemy

# Vector Store
chromadb
sentence-transformers

# News APIs
newsapi-python
finnhub-python

# Configuration
python-dotenv

# Scheduling
apscheduler

# Data Validation
pydantic

# HTTP Client
httpx

# Moneycontrol
moneycontrol-api
```

## File: src/__init__.py
```python

```

## File: src/agents/__init__.py
```python
"""
Stock Research AI — Agent modules.
"""
from src.agents.orchestrator import run_analysis
from src.agents.market_scanner import MarketScanner
```

## File: src/agents/decision_agent.py
```python
"""
Decision Agent — combines all analysis outputs into a final investment recommendation.
Produces: BUY/HOLD/SELL decision, confidence, entry, stop-loss, target, reasoning.
"""
from src.ai.llm_provider import get_llm_for_reasoning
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

    # Step 3: Compute entry/SL/target from technical data
    support = technical_result.get("support")
    resistance = technical_result.get("resistance")
    price = current_price or technical_result.get("current_price")

    entry_price = None
    stop_loss = None
    target_price = None

    if price and support and resistance:
        atr = technical_result.get("atr", 0) or 0
        entry_price = f"{round(price * 0.99, 2)} - {round(price * 1.01, 2)}"
        stop_loss = round(support - atr, 2) if atr else round(support * 0.97, 2)
        target_price = round(resistance * 1.05, 2)

    # Step 4: LLM-powered reasoning
    llm_result = _llm_decide(
        ticker, fundamental_result, technical_result,
        trend_result, news_result, final_score, rule_decision
    )

    return {
        "decision": llm_result.get("decision", rule_decision),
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
```

## File: src/agents/fundamental_agent.py
```python
"""
Fundamental Analysis Agent — evaluates financial strength and produces a score 0-10.
Uses LangChain + Gemini for LLM-powered reasoning.
"""
from src.services.fundamentals_service import get_company_fundamentals
from src.ai.llm_provider import get_llm
from langchain_core.messages import HumanMessage, SystemMessage


FUNDAMENTAL_SYSTEM_PROMPT = """You are a financial analyst specializing in fundamental analysis.
Given company financial metrics, evaluate the financial strength and produce:
1. A fundamental score from 0 to 10
2. A brief summary of strengths and weaknesses

Scoring guide:
- Revenue growth > 10%: Strong (add 2 points)
- Profit margin > 15%: Healthy (add 2 points)
- ROE > 15%: Efficient (add 1 point)
- Debt to equity < 50: Stable (add 1 point)
- Free cash flow positive: Good (add 1 point)
- Base score starts at 5

Return your response in this exact format:
SCORE: [number 0-10]
SUMMARY: [brief analysis]"""


def run_fundamental_analysis(ticker: str) -> dict:
    """
    Execute fundamental analysis for a stock.

    Returns:
        dict with keys: score, pe_ratio, revenue_growth, net_profit_growth,
              roe, debt_to_equity, free_cash_flow, operating_margin, summary
    """
    # Step 1: Fetch raw fundamental data
    fundamentals = get_company_fundamentals(ticker)

    # Step 2: Compute a rule-based score
    score = _compute_fundamental_score(fundamentals)

    # Step 3: Generate LLM summary
    summary = _generate_llm_summary(ticker, fundamentals, score)

    return {
        "score": score,
        "pe_ratio": fundamentals.get("pe_ratio"),
        "revenue_growth": fundamentals.get("revenue_growth"),
        "net_profit_growth": fundamentals.get("earnings_growth"),
        "roe": fundamentals.get("roe"),
        "debt_to_equity": fundamentals.get("debt_to_equity"),
        "free_cash_flow": fundamentals.get("free_cash_flow"),
        "operating_margin": fundamentals.get("operating_margin"),
        "profit_margin": fundamentals.get("profit_margin"),
        "summary": summary,
        "raw_data": fundamentals,
    }


def _compute_fundamental_score(data: dict) -> float:
    """Rule-based fundamental scoring (0-10)."""
    score = 5.0

    # Growth
    rev_growth = data.get("revenue_growth")
    if rev_growth is not None:
        if rev_growth > 0.10:
            score += 2
        elif rev_growth > 0:
            score += 1
        else:
            score -= 1

    # Profitability
    margin = data.get("profit_margin")
    if margin is not None:
        if margin > 0.15:
            score += 2
        elif margin > 0.05:
            score += 1
        else:
            score -= 1

    # ROE
    roe = data.get("roe")
    if roe is not None:
        if roe > 0.15:
            score += 1
        elif roe < 0:
            score -= 1

    # Stability
    dte = data.get("debt_to_equity")
    if dte is not None:
        try:
            dte = float(dte)
            if dte < 50:
                score += 1
            elif dte > 150:
                score -= 1
        except (ValueError, TypeError):
            pass

    # Free cash flow
    fcf = data.get("free_cash_flow")
    if fcf is not None and fcf > 0:
        score += 0.5

    return round(max(0.0, min(10.0, score)), 1)


def _generate_llm_summary(ticker: str, data: dict, score: float) -> str:
    """Use LLM to generate a human-readable fundamental summary."""
    try:
        llm = get_llm()
        metrics_text = "\n".join(
            f"  {k}: {v}" for k, v in data.items()
            if v is not None and k not in ("long_name", "industry", "sector")
        )
        prompt = f"""Analyze the fundamentals for {ticker}:
{metrics_text}

Rule-based score: {score}/10

Provide a 2-3 sentence summary of the company's financial health."""

        messages = [
            SystemMessage(content=FUNDAMENTAL_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
```

## File: src/agents/market_scanner.py
```python
"""
Market Scanner — scans a stock universe and ranks by opportunity score.
Updated to use the new orchestrator instead of the old StockResearchAgent.
"""
import time
from src.agents.orchestrator import run_analysis
from src.data.database import SessionLocal, ScanResult


class MarketScanner:
    """
    Scans a stock universe using the full analysis pipeline
    and ranks stocks by opportunity score.
    """

    def __init__(self, stock_universe: list):
        self.universe = stock_universe

    def run_scan(self) -> list:
        """
        Iterate over the universe, analyze each stock, store in DB, and rank.

        Returns:
            list of result dicts sorted by final score
        """
        results = []
        for ticker in self.universe:
            print(f"\nScanning {ticker}...")
            try:
                report = run_analysis(ticker)

                if "error" in report:
                    print(f"  Error: {report['error']}")
                    continue

                tech = report.get("technical", {})
                fund = report.get("fundamental", {})
                news = report.get("news", {})
                rec = report.get("recommendation", {})

                res = {
                    "ticker": ticker,
                    "technical_score": tech.get("score", 0),
                    "fundamental_score": fund.get("score", 0),
                    "news_sentiment_score": news.get("score", 0),
                    "final_score": rec.get("final_score", 0),
                    "trend": tech.get("trend", "Unknown"),
                    "recommendation": rec.get("decision", "HOLD"),
                    "confidence": rec.get("confidence", 0),
                    "reasoning": rec.get("reasoning", ""),
                }

                results.append(res)
                self._save_to_db(res)

                time.sleep(1)  # Rate limit
            except Exception as e:
                print(f"  Error scanning {ticker}: {e}")

        self._generate_report(results)
        return results

    def _save_to_db(self, res: dict):
        """Save scan result to database."""
        db = SessionLocal()
        try:
            scan_record = ScanResult(
                ticker=res["ticker"],
                technical_score=res["technical_score"],
                fundamental_score=res["fundamental_score"],
                news_sentiment_score=res["news_sentiment_score"],
                final_opportunity_score=res["final_score"],
                trend=res["trend"],
                recommendation=res["recommendation"],
            )
            db.add(scan_record)
            db.commit()
            print(f"  Saved {res['ticker']} to database.")
        except Exception as e:
            db.rollback()
            print(f"  DB save failed: {e}")
        finally:
            db.close()

    def _generate_report(self, results: list):
        """Print a formatted scanner report."""
        if not results:
            print("\nNo results to report.")
            return

        sorted_res = sorted(results, key=lambda x: x["final_score"], reverse=True)

        print(f"\n{'='*60}")
        print("  MARKET SCANNER RESULTS")
        print(f"{'='*60}")

        print("\n## Top Buy Candidates (Score >= 7)")
        for r in sorted_res:
            if r["recommendation"] == "BUY" and r["final_score"] >= 7:
                print(f"  ★ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']} | Confidence: {r['confidence']}%")

        print("\n## Watchlist (Score 5-7)")
        for r in sorted_res:
            if r["recommendation"] in ("BUY", "HOLD") and 5 <= r["final_score"] < 7:
                print(f"  ◆ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']}")

        print("\n## Risk / Bearish (Score < 4)")
        for r in sorted_res:
            if r["recommendation"] == "SELL" or r["final_score"] < 4:
                print(f"  ▼ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']}")

        print(f"\n{'='*60}\n")


if __name__ == "__main__":
    universe = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS"]
    scanner = MarketScanner(universe)
    scanner.run_scan()
```

## File: src/agents/news_agent.py
```python
"""
News Analysis Agent — fetches and analyzes financial news for sentiment.
Replaces keyword-based mock with LLM-powered sentiment analysis.
"""
from src.services.news_service import get_company_news
from src.ai.llm_provider import get_llm_for_summarization
from langchain_core.messages import HumanMessage, SystemMessage


NEWS_SYSTEM_PROMPT = """You are a financial news analyst. Given a list of recent news headlines
and summaries about a stock, determine:

1. Overall Sentiment: Bullish / Bearish / Neutral
2. A sentiment score from 0 to 10 (0 = very negative, 5 = neutral, 10 = very positive)
3. Key catalysts driving the sentiment
4. A brief summary of the news landscape

Return your response in this exact format:
SENTIMENT: [Bullish/Bearish/Neutral]
SCORE: [number 0-10]
CATALYSTS: [comma-separated list]
SUMMARY: [2-3 sentences]"""


def run_news_analysis(ticker: str, days_back: int = 30) -> dict:
    """
    Execute news analysis for a stock.

    Returns:
        dict with: sentiment, score, positive_count, negative_count,
                   neutral_count, key_headlines, catalysts, summary
    """
    # Step 1: Fetch news
    articles = get_company_news(ticker, days_back=days_back)

    if not articles:
        return {
            "sentiment": "Neutral",
            "score": 5.0,
            "positive_count": 0,
            "negative_count": 0,
            "neutral_count": 0,
            "key_headlines": [],
            "catalysts": [],
            "summary": "No recent news available for analysis.",
        }

    # Step 2: Rule-based quick classification
    pos, neg, neu = _classify_articles(articles)

    # Step 3: LLM-powered deep analysis
    llm_result = _llm_analyze_news(ticker, articles)

    # Step 4: Combine results
    key_headlines = [a["title"] for a in articles[:5]]

    return {
        "sentiment": llm_result.get("sentiment", _rule_sentiment(pos, neg, neu)),
        "score": llm_result.get("score", _rule_score(pos, neg, len(articles))),
        "positive_count": pos,
        "negative_count": neg,
        "neutral_count": neu,
        "key_headlines": key_headlines,
        "catalysts": llm_result.get("catalysts", []),
        "summary": llm_result.get("summary", ""),
    }


def _classify_articles(articles: list) -> tuple:
    """Quick keyword-based classification as a baseline."""
    pos_words = {"growth", "up", "surge", "profits", "positive", "buy", "gain",
                 "high", "beats", "strong", "upgrade", "bullish", "record"}
    neg_words = {"drop", "down", "fall", "loss", "negative", "sell", "lawsuit",
                 "penalty", "miss", "weak", "downgrade", "bearish", "decline"}

    pos = neg = neu = 0
    for article in articles:
        text = (article.get("title", "") + " " + article.get("summary", "")).lower()
        p = sum(1 for w in pos_words if w in text)
        n = sum(1 for w in neg_words if w in text)

        if p > n:
            pos += 1
        elif n > p:
            neg += 1
        else:
            neu += 1

    return pos, neg, neu


def _rule_sentiment(pos: int, neg: int, neu: int) -> str:
    total = pos + neg + neu
    if total == 0:
        return "Neutral"
    if pos / total > 0.5:
        return "Bullish"
    if neg / total > 0.5:
        return "Bearish"
    return "Neutral"


def _rule_score(pos: int, neg: int, total: int) -> float:
    if total == 0:
        return 5.0
    score = 5.0 + (pos / total * 5) - (neg / total * 5)
    return round(max(0.0, min(10.0, score)), 1)


def _llm_analyze_news(ticker: str, articles: list) -> dict:
    """Use LLM for deep sentiment analysis of news articles."""
    try:
        llm = get_llm_for_summarization()

        # Format articles for the prompt
        articles_text = ""
        for i, a in enumerate(articles[:10], 1):
            articles_text += f"\n{i}. {a.get('title', 'No title')}"
            if a.get("summary"):
                articles_text += f"\n   {a['summary'][:200]}"

        prompt = f"""Analyze these recent news articles about {ticker}:
{articles_text}

Determine the overall sentiment, score, key catalysts, and provide a summary."""

        messages = [
            SystemMessage(content=NEWS_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return _parse_llm_response(response.content)

    except Exception:
        return {}


def _parse_llm_response(text: str) -> dict:
    """Parse the structured LLM response."""
    result = {}
    for line in text.strip().split("\n"):
        line = line.strip()
        if line.startswith("SENTIMENT:"):
            result["sentiment"] = line.split(":", 1)[1].strip()
        elif line.startswith("SCORE:"):
            try:
                result["score"] = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("CATALYSTS:"):
            cats = line.split(":", 1)[1].strip()
            result["catalysts"] = [c.strip() for c in cats.split(",") if c.strip()]
        elif line.startswith("SUMMARY:"):
            result["summary"] = line.split(":", 1)[1].strip()
    return result
```

## File: src/agents/orchestrator.py
```python
"""
Orchestrator — LangGraph-based workflow that coordinates all agents.
Accepts user query → resolves ticker → runs all agents → research (if BUY/SELL) → returns StockReport.
"""
import json
from typing import TypedDict, Optional
from langgraph.graph import StateGraph, END

from src.services.fundamentals_service import get_company_fundamentals
from src.agents.fundamental_agent import run_fundamental_analysis
from src.agents.technical_agent import run_technical_analysis
from src.agents.trend_agent import run_trend_analysis
from src.agents.news_agent import run_news_analysis
from src.agents.decision_agent import run_decision_analysis
from src.agents.research_agent import run_research
from src.data.schemas import (
    StockReport, CompanyOverview, TechnicalAnalysis, FundamentalAnalysis,
    TrendAnalysis, NewsSentiment, Recommendation, RecommendationType,
    ResearchBrief,
)


# --- State definition for the LangGraph workflow ---

class AnalysisState(TypedDict):
    """State passed between nodes in the analysis graph."""
    ticker: str
    company_overview: Optional[dict]
    fundamental_result: Optional[dict]
    technical_result: Optional[dict]
    trend_result: Optional[dict]
    news_result: Optional[dict]
    decision_result: Optional[dict]
    research_result: Optional[dict]
    error: Optional[str]


# --- Node functions ---

def resolve_ticker_node(state: AnalysisState) -> dict:
    """Step 1: Resolve ticker and fetch company overview."""
    ticker = state["ticker"]
    try:
        fundamentals = get_company_fundamentals(ticker)
        overview = {
            "ticker": ticker,
            "name": fundamentals.get("long_name", "Unknown"),
            "industry": fundamentals.get("industry", "Unknown"),
            "sector": fundamentals.get("sector", "Unknown"),
            "market_cap": fundamentals.get("market_cap"),
        }
        return {"company_overview": overview}
    except Exception as e:
        return {"error": f"Failed to resolve ticker: {e}"}


def fundamental_node(state: AnalysisState) -> dict:
    """Step 2: Run fundamental analysis."""
    try:
        result = run_fundamental_analysis(state["ticker"])
        return {"fundamental_result": result}
    except Exception as e:
        return {"fundamental_result": {"score": 5.0, "summary": f"Error: {e}"}}


def technical_node(state: AnalysisState) -> dict:
    """Step 3: Run technical analysis."""
    try:
        result = run_technical_analysis(state["ticker"])
        return {"technical_result": result}
    except Exception as e:
        return {"technical_result": {"score": 5.0, "trend": "Unknown", "summary": f"Error: {e}"}}


def trend_node(state: AnalysisState) -> dict:
    """Step 4: Run trend analysis."""
    try:
        result = run_trend_analysis(state["ticker"])
        return {"trend_result": result}
    except Exception as e:
        return {"trend_result": {"trend_direction": "Unknown", "summary": f"Error: {e}"}}


def news_node(state: AnalysisState) -> dict:
    """Step 5: Run news analysis."""
    try:
        result = run_news_analysis(state["ticker"])
        return {"news_result": result}
    except Exception as e:
        return {"news_result": {"score": 5.0, "sentiment": "Neutral", "summary": f"Error: {e}"}}


def decision_node(state: AnalysisState) -> dict:
    """Step 6: Run decision analysis combining all results."""
    try:
        result = run_decision_analysis(
            ticker=state["ticker"],
            fundamental_result=state.get("fundamental_result", {}),
            technical_result=state.get("technical_result", {}),
            trend_result=state.get("trend_result", {}),
            news_result=state.get("news_result", {}),
        )
        return {"decision_result": result}
    except Exception as e:
        return {"decision_result": {"decision": "HOLD", "reasoning": f"Error: {e}", "final_score": 5.0}}


def research_node(state: AnalysisState) -> dict:
    """Step 7: Post-decision research — fetch Moneycontrol data for BUY/SELL decisions."""
    decision = state.get("decision_result", {})
    decision_type = decision.get("decision", "HOLD")

    if decision_type in ("BUY", "SELL"):
        print(f"\n  📊 Running Moneycontrol research for {decision_type} recommendation...")
        try:
            result = run_research(
                ticker=state["ticker"],
                decision=decision_type,
                reasoning=decision.get("reasoning", ""),
            )
            return {"research_result": result}
        except Exception as e:
            print(f"  Research failed: {e}")
            return {"research_result": {"research_summary": f"Research unavailable: {e}"}}
    else:
        print(f"\n  ⏭️  Skipping research (decision is {decision_type})")
        return {"research_result": None}


def should_continue(state: AnalysisState) -> str:
    """Check if we should continue after ticker resolution."""
    if state.get("error"):
        return END
    return "run_agents"


# --- Build the LangGraph workflow ---

def build_analysis_graph() -> StateGraph:
    """Construct the LangGraph workflow for stock analysis."""
    workflow = StateGraph(AnalysisState)

    # Add nodes
    workflow.add_node("resolve_ticker", resolve_ticker_node)
    workflow.add_node("fundamental_analysis", fundamental_node)
    workflow.add_node("technical_analysis", technical_node)
    workflow.add_node("trend_analysis", trend_node)
    workflow.add_node("news_analysis", news_node)
    workflow.add_node("decision", decision_node)
    workflow.add_node("research", research_node)

    # Set entry point
    workflow.set_entry_point("resolve_ticker")

    # Sequential pipeline: resolve → fundamental → technical → trend → news → decision → research → END
    workflow.add_edge("resolve_ticker", "fundamental_analysis")
    workflow.add_edge("fundamental_analysis", "technical_analysis")
    workflow.add_edge("technical_analysis", "trend_analysis")
    workflow.add_edge("trend_analysis", "news_analysis")
    workflow.add_edge("news_analysis", "decision")
    workflow.add_edge("decision", "research")
    workflow.add_edge("research", END)

    return workflow.compile()


# --- Public API ---

def run_analysis(ticker: str) -> dict:
    """
    Execute the full stock analysis pipeline.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS', 'AAPL')

    Returns:
        dict: Complete analysis report (serialized StockReport)
    """
    graph = build_analysis_graph()

    initial_state: AnalysisState = {
        "ticker": ticker,
        "company_overview": None,
        "fundamental_result": None,
        "technical_result": None,
        "trend_result": None,
        "news_result": None,
        "decision_result": None,
        "research_result": None,
        "error": None,
    }

    print(f"\n{'='*60}")
    print(f"  Starting Full Analysis for: {ticker}")
    print(f"{'='*60}\n")

    # Run the graph
    final_state = graph.invoke(initial_state)

    if final_state.get("error"):
        return {"error": final_state["error"]}

    # Build structured report
    report = _build_report(final_state)
    return report


def _build_report(state: dict) -> dict:
    """Convert the final state into a structured StockReport dict."""
    overview = state.get("company_overview", {})
    fund = state.get("fundamental_result", {})
    tech = state.get("technical_result", {})
    trend = state.get("trend_result", {})
    news = state.get("news_result", {})
    decision = state.get("decision_result", {})
    research = state.get("research_result")

    try:
        # Build research brief if available
        research_brief = None
        if research:
            research_brief = ResearchBrief(
                moneycontrol_news=research.get("moneycontrol_news", []),
                mc_price_data=research.get("mc_price_data"),
                key_developments=research.get("key_developments", []),
                risks=research.get("risks", []),
                research_summary=research.get("research_summary", ""),
            )

        report = StockReport(
            company=CompanyOverview(
                ticker=overview.get("ticker", ""),
                name=overview.get("name", "Unknown"),
                industry=overview.get("industry", "Unknown"),
                sector=overview.get("sector", "Unknown"),
                market_cap=overview.get("market_cap"),
            ),
            technical=TechnicalAnalysis(
                trend=tech.get("trend", "Unknown"),
                score=tech.get("score", 5.0),
                rsi=tech.get("rsi"),
                macd_signal=tech.get("macd_signal"),
                sma_50=tech.get("sma_50"),
                sma_200=tech.get("sma_200"),
                bollinger_upper=tech.get("bollinger_upper"),
                bollinger_lower=tech.get("bollinger_lower"),
                atr=tech.get("atr"),
                volume_trend=tech.get("volume_trend"),
                support=tech.get("support"),
                resistance=tech.get("resistance"),
            ),
            fundamental=FundamentalAnalysis(
                score=fund.get("score", 5.0),
                pe_ratio=fund.get("pe_ratio"),
                revenue_growth=fund.get("revenue_growth"),
                net_profit_growth=fund.get("net_profit_growth"),
                roe=fund.get("roe"),
                debt_to_equity=fund.get("debt_to_equity"),
                free_cash_flow=fund.get("free_cash_flow"),
                operating_margin=fund.get("operating_margin"),
                summary=fund.get("summary", ""),
            ),
            trend=TrendAnalysis(
                cagr_5y=trend.get("cagr_5y"),
                historical_volatility=trend.get("historical_volatility"),
                max_drawdown=trend.get("max_drawdown"),
                trend_direction=trend.get("trend_direction", "Unknown"),
                trend_strength=trend.get("trend_strength"),
                summary=trend.get("summary", ""),
            ),
            news=NewsSentiment(
                sentiment=news.get("sentiment", "Neutral"),
                score=news.get("score", 5.0),
                positive_count=news.get("positive_count", 0),
                negative_count=news.get("negative_count", 0),
                neutral_count=news.get("neutral_count", 0),
                key_headlines=news.get("key_headlines", []),
                catalysts=news.get("catalysts", []),
                summary=news.get("summary", ""),
            ),
            recommendation=Recommendation(
                decision=RecommendationType(decision.get("decision", "HOLD")),
                confidence=decision.get("confidence", 50.0),
                entry_price=str(decision.get("entry_price", "")) if decision.get("entry_price") else None,
                stop_loss=decision.get("stop_loss") if isinstance(decision.get("stop_loss"), (int, float)) else None,
                target_price=decision.get("target_price") if isinstance(decision.get("target_price"), (int, float)) else None,
                reasoning=decision.get("reasoning", ""),
                final_score=decision.get("final_score", 5.0),
            ),
            research=research_brief,
        )
        return report.model_dump()
    except Exception as e:
        # Fallback: return raw data if Pydantic validation fails
        return {
            "company": overview,
            "technical": tech,
            "fundamental": fund,
            "trend": trend,
            "news": news,
            "recommendation": decision,
            "research": research,
            "validation_error": str(e),
        }


if __name__ == "__main__":
    result = run_analysis("RELIANCE.NS")
    print(json.dumps(result, indent=2, default=str))
```

## File: src/agents/research_agent.py
```python
"""
Research Agent — runs after the Decision Agent for BUY/SELL recommendations.
Fetches deeper market context from Moneycontrol (news + price) and uses
the LLM to synthesize a research brief with key developments and risks.
"""
from src.services.moneycontrol_service import (
    get_mc_news_for_ticker,
    get_mc_price,
    get_mc_all_news,
    search_mc_news,
)
from src.ai.llm_provider import get_llm
from langchain_core.messages import HumanMessage, SystemMessage


RESEARCH_SYSTEM_PROMPT = """You are a senior equity/commodity research analyst.
You have been given a BUY or SELL recommendation for a stock or commodity.
Using the Moneycontrol news articles and price data provided, produce a
concise research brief. Your brief must include:

1. KEY DEVELOPMENTS: 3-5 bullet points of recent news events that impact this asset
2. RISKS: 2-3 key risks an investor should be aware of
3. RESEARCH SUMMARY: A 3-4 sentence synthesis of all information

Be specific, cite article titles when relevant, and ground your analysis in facts.

Return your response in this exact format:
KEY_DEVELOPMENTS:
- [bullet 1]
- [bullet 2]
- [bullet 3]
RISKS:
- [risk 1]
- [risk 2]
RESEARCH_SUMMARY: [your 3-4 sentence summary]"""


def run_research(ticker: str, decision: str, reasoning: str = "") -> dict:
    """
    Execute post-decision research for a stock or commodity.

    Fetches Moneycontrol data and produces an LLM-powered research brief.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS') or commodity name
        decision: The recommendation (BUY/SELL)
        reasoning: The decision agent's reasoning for context

    Returns:
        dict with: moneycontrol_news, mc_price_data, key_developments,
                   risks, research_summary
    """
    # Step 1: Fetch Moneycontrol news for the ticker
    mc_news = get_mc_news_for_ticker(ticker)

    # Step 2: Also search broader Moneycontrol news by keyword
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    broader_news = search_mc_news(clean_name)

    # Merge and deduplicate by title
    seen_titles = {a["title"] for a in mc_news if a.get("title")}
    for article in broader_news:
        if article.get("title") and article["title"] not in seen_titles:
            mc_news.append({
                "title": article.get("title", ""),
                "summary": "",
                "source": "Moneycontrol",
                "url": article.get("link", ""),
                "publication_date": article.get("date", ""),
            })
            seen_titles.add(article["title"])

    # Step 3: Fetch Moneycontrol price data
    mc_price = get_mc_price(ticker)

    # Step 4: LLM-powered research synthesis
    llm_result = _llm_research(ticker, decision, reasoning, mc_news, mc_price)

    return {
        "moneycontrol_news": mc_news[:10],  # Limit to 10 articles
        "mc_price_data": mc_price if "error" not in mc_price else None,
        "key_developments": llm_result.get("key_developments", []),
        "risks": llm_result.get("risks", []),
        "research_summary": llm_result.get("research_summary", ""),
    }


def run_commodity_research(commodity: str) -> dict:
    """
    Research a commodity by searching Moneycontrol news.
    Commodities don't have exchange tickers, so we search by name.

    Args:
        commodity: Commodity name (e.g., 'Gold', 'Crude Oil', 'Silver')

    Returns:
        dict with news articles and LLM research summary
    """
    # Search Moneycontrol news for the commodity
    mc_news = search_mc_news(commodity)

    # Also try with related terms
    commodity_aliases = _get_commodity_aliases(commodity)
    for alias in commodity_aliases:
        additional = search_mc_news(alias)
        seen = {a.get("title", "") for a in mc_news}
        for article in additional:
            if article.get("title") and article["title"] not in seen:
                mc_news.append(article)
                seen.add(article["title"])

    # Convert to standard article format
    normalized = []
    for a in mc_news:
        normalized.append({
            "title": a.get("title", ""),
            "summary": "",
            "source": "Moneycontrol",
            "url": a.get("link", ""),
            "publication_date": a.get("date", ""),
        })

    # LLM summary
    llm_result = _llm_research(
        commodity, "RESEARCH", "", normalized, {}
    )

    return {
        "commodity": commodity,
        "moneycontrol_news": normalized[:10],
        "key_developments": llm_result.get("key_developments", []),
        "risks": llm_result.get("risks", []),
        "research_summary": llm_result.get("research_summary", ""),
    }


def _get_commodity_aliases(commodity: str) -> list:
    """Return common search aliases for commodities."""
    aliases = {
        "gold": ["gold price", "gold rate", "MCX gold"],
        "silver": ["silver price", "silver rate", "MCX silver"],
        "crude oil": ["crude oil price", "brent crude", "WTI crude"],
        "natural gas": ["natural gas price", "MCX natural gas"],
        "copper": ["copper price", "MCX copper"],
        "aluminium": ["aluminium price"],
        "zinc": ["zinc price"],
        "cotton": ["cotton price", "MCX cotton"],
    }
    return aliases.get(commodity.lower(), [])


def _llm_research(
    ticker: str,
    decision: str,
    reasoning: str,
    news: list,
    price_data: dict,
) -> dict:
    """Use LLM to synthesize a research brief from Moneycontrol data."""
    try:
        llm = get_llm()

        # Format news for the prompt
        news_text = ""
        for i, a in enumerate(news[:10], 1):
            news_text += f"\n{i}. {a.get('title', 'No title')}"
            if a.get("publication_date"):
                news_text += f" ({a['publication_date']})"

        if not news_text:
            news_text = "\nNo recent Moneycontrol news available."

        # Format price data
        price_text = ""
        if price_data and "error" not in price_data:
            price_text = f"\nMoneycontrol Price Data: {price_data}"

        prompt = f"""Research brief for {ticker} (Recommendation: {decision})

Decision reasoning: {reasoning or 'Not provided'}

Recent Moneycontrol News:{news_text}
{price_text}

Based on this information, produce your research brief."""

        messages = [
            SystemMessage(content=RESEARCH_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return _parse_research_response(response.content)

    except Exception as e:
        return {
            "research_summary": f"Research synthesis unavailable: {e}",
            "key_developments": [],
            "risks": [],
        }


def _parse_research_response(text: str) -> dict:
    """Parse the structured LLM research response."""
    result = {
        "key_developments": [],
        "risks": [],
        "research_summary": "",
    }

    current_section = None
    for line in text.strip().split("\n"):
        line = line.strip()

        if line.startswith("KEY_DEVELOPMENTS:"):
            current_section = "key_developments"
            continue
        elif line.startswith("RISKS:"):
            current_section = "risks"
            continue
        elif line.startswith("RESEARCH_SUMMARY:"):
            result["research_summary"] = line.split(":", 1)[1].strip()
            current_section = "summary_continuation"
            continue

        # Collect bullet points
        if current_section in ("key_developments", "risks") and line.startswith("- "):
            result[current_section].append(line[2:].strip())
        elif current_section == "summary_continuation" and line:
            result["research_summary"] += " " + line

    return result
```

## File: src/agents/technical_agent.py
```python
"""
Technical Analysis Agent — evaluates price behavior and trading indicators.
Uses pandas-ta indicators + LLM reasoning.
"""
from src.services.market_data_service import get_historical_prices
from src.analysis.technical_indicators import compute_technical_indicators
from src.ai.llm_provider import get_llm
from langchain_core.messages import HumanMessage, SystemMessage


TECHNICAL_SYSTEM_PROMPT = """You are a technical analyst specializing in stock price analysis.
Given technical indicators, evaluate the price behavior and determine:
1. Trend direction (Bullish / Bearish / Sideways)
2. A technical score from 0 to 10
3. Support and resistance levels
4. Key observations

Return your response in this exact format:
TREND: [Bullish/Bearish/Sideways]
SCORE: [number 0-10]
OBSERVATIONS: [brief analysis]"""


def run_technical_analysis(ticker: str, period: str = "5y") -> dict:
    """
    Execute technical analysis for a stock.

    Returns:
        dict with: trend, score, rsi, macd_signal, sma_50, sma_200,
                   bollinger_upper, bollinger_lower, atr, volume_trend,
                   support, resistance, summary
    """
    # Step 1: Fetch historical prices
    price_df = get_historical_prices(ticker, period=period)
    if price_df.empty:
        return {"error": "No price data available", "score": 0, "trend": "Unknown"}

    # Step 2: Compute indicators
    indicators = compute_technical_indicators(price_df)
    if "error" in indicators:
        return indicators

    # Step 3: Rule-based scoring
    score, trend = _compute_technical_score(indicators)

    # Step 4: LLM summary
    summary = _generate_llm_summary(ticker, indicators, score, trend)

    return {
        "trend": trend,
        "score": score,
        "rsi": indicators.get("rsi"),
        "macd_signal": indicators.get("macd_crossover", "Neutral"),
        "sma_50": indicators.get("sma_50"),
        "sma_200": indicators.get("sma_200"),
        "bollinger_upper": indicators.get("bollinger_upper"),
        "bollinger_lower": indicators.get("bollinger_lower"),
        "atr": indicators.get("atr"),
        "volume_trend": indicators.get("volume_trend"),
        "support": indicators.get("support"),
        "resistance": indicators.get("resistance"),
        "current_price": indicators.get("current_price"),
        "summary": summary,
    }


def _compute_technical_score(indicators: dict) -> tuple:
    """Rule-based technical scoring. Returns (score, trend)."""
    score = 5.0
    trend = "Sideways"

    sma_50 = indicators.get("sma_50")
    sma_200 = indicators.get("sma_200")
    rsi = indicators.get("rsi")

    # Moving average crossover
    if sma_50 is not None and sma_200 is not None:
        if sma_50 > sma_200:
            trend = "Bullish"
            score += 2
        elif sma_50 < sma_200:
            trend = "Bearish"
            score -= 2

    # RSI
    if rsi is not None:
        if rsi > 70:
            score -= 1  # Overbought
        elif rsi < 30:
            score += 1  # Oversold rebound opportunity
        elif 55 <= rsi <= 70:
            score += 1  # Strong momentum

    # MACD crossover
    macd_cross = indicators.get("macd_crossover")
    if macd_cross == "Bullish crossover":
        score += 1
    elif macd_cross == "Bearish crossover":
        score -= 1

    # Volume trend
    vol_trend = indicators.get("volume_trend")
    if vol_trend == "Increasing" and trend == "Bullish":
        score += 0.5
    elif vol_trend == "Increasing" and trend == "Bearish":
        score -= 0.5

    score = round(max(0.0, min(10.0, score)), 1)
    return score, trend


def _generate_llm_summary(ticker: str, indicators: dict, score: float, trend: str) -> str:
    """Use LLM to generate a human-readable technical summary."""
    try:
        llm = get_llm()
        indicators_text = "\n".join(
            f"  {k}: {v}" for k, v in indicators.items() if v is not None
        )
        prompt = f"""Analyze the technical indicators for {ticker}:
{indicators_text}

Rule-based score: {score}/10
Trend: {trend}

Provide a 2-3 sentence technical analysis summary."""

        messages = [
            SystemMessage(content=TECHNICAL_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
```

## File: src/agents/trend_agent.py
```python
"""
Trend Analysis Agent — analyzes long-term market structure.
Evaluates 5-year CAGR, volatility, drawdowns, and trend strength.
"""
from src.services.market_data_service import get_historical_prices
from src.analysis.trend_analysis import compute_trend_analysis
from src.ai.llm_provider import get_llm
from langchain_core.messages import HumanMessage, SystemMessage


TREND_SYSTEM_PROMPT = """You are a market strategist analyzing long-term stock trends.
Given trend metrics including CAGR, volatility, drawdowns, and trend direction,
provide a concise summary of the stock's long-term behavior and what this means
for an investor. Be specific about numbers and time periods."""


def run_trend_analysis(ticker: str, period: str = "5y") -> dict:
    """
    Execute long-term trend analysis for a stock.

    Returns:
        dict with: cagr_5y, historical_volatility, max_drawdown,
                   trend_direction, trend_strength, summary
    """
    # Step 1: Fetch historical prices
    price_df = get_historical_prices(ticker, period=period)
    if price_df.empty:
        return {"error": "No price data available"}

    # Step 2: Compute trend metrics
    trend_data = compute_trend_analysis(price_df)
    if "error" in trend_data:
        return trend_data

    # Step 3: LLM summary
    summary = _generate_llm_summary(ticker, trend_data)

    return {
        "cagr_5y": trend_data.get("cagr_5y"),
        "historical_volatility": trend_data.get("historical_volatility"),
        "max_drawdown": trend_data.get("max_drawdown"),
        "trend_direction": trend_data.get("trend_direction", "Unknown"),
        "trend_strength": trend_data.get("trend_strength", "Unknown"),
        "major_drawdowns_count": trend_data.get("major_drawdowns_count", 0),
        "avg_correction_cycle_months": trend_data.get("avg_correction_cycle_months"),
        "summary": summary,
    }


def _generate_llm_summary(ticker: str, trend_data: dict) -> str:
    """Use LLM to generate a human-readable trend summary."""
    try:
        llm = get_llm()
        metrics_text = "\n".join(
            f"  {k}: {v}" for k, v in trend_data.items() if v is not None
        )
        prompt = f"""Analyze the long-term trend for {ticker}:
{metrics_text}

Provide a 2-3 sentence summary of the stock's long-term trend behavior
and what it suggests for investors."""

        messages = [
            SystemMessage(content=TREND_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = llm.invoke(messages)
        return response.content.strip()
    except Exception as e:
        return f"LLM analysis unavailable: {e}"
```

## File: src/ai/__init__.py
```python

```

## File: src/ai/llm_provider.py
```python
"""
LLM Provider — configures and provides LLM instances for agents.
Primary: Google Gemini (gemini-2.0-flash) | Fallback: Groq (DeepSeek)
"""
import os
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")


def get_llm(model: str = "gemini-2.0-flash", temperature: float = 0.3):
    """
    Returns the primary LLM instance (Gemini).
    Falls back to Groq/DeepSeek if Gemini key is not available.

    Args:
        model: Model name to use
        temperature: Sampling temperature

    Returns:
        LangChain ChatModel instance
    """
    if GEMINI_API_KEY:
        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=GEMINI_API_KEY,
            temperature=temperature,
            convert_system_message_to_human=True,
        )

    if GROQ_API_KEY:
        # Fallback to Groq (DeepSeek or other models)
        try:
            from langchain_community.chat_models import ChatOpenAI

            return ChatOpenAI(
                model="deepseek-r1-distill-llama-70b",
                openai_api_key=GROQ_API_KEY,
                openai_api_base="https://api.groq.com/openai/v1",
                temperature=temperature,
            )
        except ImportError:
            pass

    raise ValueError(
        "No LLM API key configured. Set GEMINI_API_KEY or GROQ_API_KEY in .env"
    )


def get_llm_for_reasoning(temperature: float = 0.2):
    """
    Returns an LLM configured for deeper reasoning tasks (lower temperature).
    Used by the Decision Agent for investment recommendations.
    """
    return get_llm(temperature=temperature)


def get_llm_for_summarization(temperature: float = 0.4):
    """
    Returns an LLM configured for summarization tasks (slightly higher temperature).
    Used by the News Agent for sentiment analysis and headline summarization.
    """
    return get_llm(temperature=temperature)
```

## File: src/analysis/__init__.py
```python

```

## File: src/analysis/technical_indicators.py
```python
"""
Technical Indicators — computes RSI, MACD, SMA, Bollinger Bands, ATR, volume trend.
Uses pandas-ta for reliable calculations.
"""
import pandas as pd

try:
    import pandas_ta as ta

    HAS_PANDAS_TA = True
except ImportError:
    HAS_PANDAS_TA = False

import numpy as np


def compute_technical_indicators(df: pd.DataFrame) -> dict:
    """
    Compute a comprehensive set of technical indicators from OHLCV data.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume

    Returns:
        dict of computed indicators
    """
    if df.empty or len(df) < 50:
        return {"error": "Insufficient data for technical analysis"}

    closes = df["close"]
    highs = df["high"]
    lows = df["low"]
    volumes = df["volume"]

    indicators = {}

    if HAS_PANDAS_TA:
        # --- pandas-ta powered calculations ---
        # RSI (14-period)
        rsi = ta.rsi(closes, length=14)
        indicators["rsi"] = round(rsi.iloc[-1], 2) if rsi is not None and not rsi.empty else None

        # MACD (12, 26, 9)
        macd_result = ta.macd(closes, fast=12, slow=26, signal=9)
        if macd_result is not None and not macd_result.empty:
            macd_line = macd_result.iloc[-1, 0]
            signal_line = macd_result.iloc[-1, 2] if macd_result.shape[1] > 2 else None
            histogram = macd_result.iloc[-1, 1] if macd_result.shape[1] > 1 else None
            indicators["macd_line"] = round(macd_line, 2) if not pd.isna(macd_line) else None
            indicators["macd_signal"] = round(signal_line, 2) if signal_line and not pd.isna(signal_line) else None
            indicators["macd_histogram"] = round(histogram, 2) if histogram and not pd.isna(histogram) else None

            # Determine crossover
            if indicators["macd_line"] is not None and indicators["macd_signal"] is not None:
                if indicators["macd_line"] > indicators["macd_signal"]:
                    indicators["macd_crossover"] = "Bullish crossover"
                else:
                    indicators["macd_crossover"] = "Bearish crossover"

        # SMAs
        sma_50 = ta.sma(closes, length=50)
        sma_200 = ta.sma(closes, length=200) if len(closes) >= 200 else None
        indicators["sma_50"] = round(sma_50.iloc[-1], 2) if sma_50 is not None and not sma_50.empty else None
        indicators["sma_200"] = round(sma_200.iloc[-1], 2) if sma_200 is not None and not sma_200.empty else None

        # Bollinger Bands (20-period, 2 std)
        bbands = ta.bbands(closes, length=20, std=2)
        if bbands is not None and not bbands.empty:
            indicators["bollinger_upper"] = round(bbands.iloc[-1, 0], 2) if not pd.isna(bbands.iloc[-1, 0]) else None
            indicators["bollinger_lower"] = round(bbands.iloc[-1, 2], 2) if bbands.shape[1] > 2 and not pd.isna(bbands.iloc[-1, 2]) else None

        # ATR (14-period)
        atr = ta.atr(highs, lows, closes, length=14)
        indicators["atr"] = round(atr.iloc[-1], 2) if atr is not None and not atr.empty else None

    else:
        # --- Fallback: manual calculations (no pandas-ta) ---
        # RSI
        delta = closes.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rs.replace([np.inf, -np.inf], np.nan, inplace=True)
        rsi = 100 - (100 / (1 + rs))
        indicators["rsi"] = round(rsi.iloc[-1], 2) if not pd.isna(rsi.iloc[-1]) else None

        # MACD
        exp12 = closes.ewm(span=12, adjust=False).mean()
        exp26 = closes.ewm(span=26, adjust=False).mean()
        macd_line = exp12 - exp26
        signal_line = macd_line.ewm(span=9, adjust=False).mean()
        histogram = macd_line - signal_line
        indicators["macd_line"] = round(macd_line.iloc[-1], 2)
        indicators["macd_signal"] = round(signal_line.iloc[-1], 2)
        indicators["macd_histogram"] = round(histogram.iloc[-1], 2)
        if macd_line.iloc[-1] > signal_line.iloc[-1]:
            indicators["macd_crossover"] = "Bullish crossover"
        else:
            indicators["macd_crossover"] = "Bearish crossover"

        # SMAs
        sma_50 = closes.rolling(window=50).mean()
        indicators["sma_50"] = round(sma_50.iloc[-1], 2) if not pd.isna(sma_50.iloc[-1]) else None
        if len(closes) >= 200:
            sma_200 = closes.rolling(window=200).mean()
            indicators["sma_200"] = round(sma_200.iloc[-1], 2) if not pd.isna(sma_200.iloc[-1]) else None

        # Bollinger Bands
        bb_sma = closes.rolling(window=20).mean()
        bb_std = closes.rolling(window=20).std()
        indicators["bollinger_upper"] = round((bb_sma + 2 * bb_std).iloc[-1], 2)
        indicators["bollinger_lower"] = round((bb_sma - 2 * bb_std).iloc[-1], 2)

        # ATR
        tr = pd.DataFrame({
            "hl": highs - lows,
            "hc": (highs - closes.shift()).abs(),
            "lc": (lows - closes.shift()).abs(),
        }).max(axis=1)
        atr = tr.rolling(window=14).mean()
        indicators["atr"] = round(atr.iloc[-1], 2) if not pd.isna(atr.iloc[-1]) else None

    # --- Common calculations ---
    # Volume trend (compare recent 20-day avg vs 50-day avg)
    vol_20 = volumes.tail(20).mean()
    vol_50 = volumes.tail(50).mean()
    if vol_50 > 0:
        vol_ratio = vol_20 / vol_50
        if vol_ratio > 1.2:
            indicators["volume_trend"] = "Increasing"
        elif vol_ratio < 0.8:
            indicators["volume_trend"] = "Decreasing"
        else:
            indicators["volume_trend"] = "Stable"

    # Support and Resistance (simple recent min/max 20 days)
    recent = df.tail(20)
    indicators["support"] = round(recent["low"].min(), 2)
    indicators["resistance"] = round(recent["high"].max(), 2)

    # Current price
    indicators["current_price"] = round(closes.iloc[-1], 2)

    return indicators
```

## File: src/analysis/trend_analysis.py
```python
"""
Trend Analysis — evaluates long-term market structure.
Computes 5-year CAGR, historical volatility, drawdowns, and trend direction.
"""
import pandas as pd
import numpy as np


def compute_trend_analysis(df: pd.DataFrame) -> dict:
    """
    Perform long-term trend analysis on historical price data.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume

    Returns:
        dict with trend metrics
    """
    if df.empty or len(df) < 50:
        return {"error": "Insufficient data for trend analysis"}

    closes = df["close"]

    result = {}

    # --- 5-Year CAGR ---
    # Use the available data range
    start_price = closes.iloc[0]
    end_price = closes.iloc[-1]
    n_days = len(closes)
    n_years = n_days / 252  # Trading days per year

    if start_price > 0 and n_years > 0:
        cagr = ((end_price / start_price) ** (1 / n_years) - 1) * 100
        result["cagr_5y"] = round(cagr, 2)
    else:
        result["cagr_5y"] = None

    # --- Historical Volatility (annualized) ---
    daily_returns = closes.pct_change().dropna()
    volatility = daily_returns.std() * np.sqrt(252) * 100  # As percentage
    result["historical_volatility"] = round(volatility, 2)

    # --- Maximum Drawdown ---
    cumulative_max = closes.cummax()
    drawdown = (closes - cumulative_max) / cumulative_max
    max_drawdown = drawdown.min() * 100  # As percentage
    result["max_drawdown"] = round(max_drawdown, 2)

    # --- Major Drawdowns (> 10%) ---
    significant_drawdowns = []
    in_drawdown = False
    dd_start = None

    for i in range(len(drawdown)):
        if drawdown.iloc[i] < -0.10 and not in_drawdown:
            in_drawdown = True
            dd_start = i
        elif drawdown.iloc[i] >= -0.02 and in_drawdown:
            in_drawdown = False
            if dd_start is not None:
                dd_depth = drawdown.iloc[dd_start:i].min() * 100
                significant_drawdowns.append(round(dd_depth, 2))

    result["major_drawdowns_count"] = len(significant_drawdowns)

    # --- Trend Direction ---
    # Compare 50-day MA vs 200-day MA and price position
    if len(closes) >= 200:
        sma_50 = closes.rolling(50).mean().iloc[-1]
        sma_200 = closes.rolling(200).mean().iloc[-1]
        current = closes.iloc[-1]

        if sma_50 > sma_200 and current > sma_50:
            result["trend_direction"] = "Strong Uptrend"
            result["trend_strength"] = "Strong"
        elif sma_50 > sma_200:
            result["trend_direction"] = "Uptrend"
            result["trend_strength"] = "Moderate"
        elif sma_50 < sma_200 and current < sma_50:
            result["trend_direction"] = "Strong Downtrend"
            result["trend_strength"] = "Strong"
        elif sma_50 < sma_200:
            result["trend_direction"] = "Downtrend"
            result["trend_strength"] = "Moderate"
        else:
            result["trend_direction"] = "Sideways"
            result["trend_strength"] = "Weak"
    else:
        # Simpler check with shorter MAs
        sma_20 = closes.rolling(20).mean().iloc[-1]
        sma_50 = closes.rolling(50).mean().iloc[-1] if len(closes) >= 50 else None

        if sma_50 and sma_20 > sma_50:
            result["trend_direction"] = "Uptrend"
            result["trend_strength"] = "Moderate"
        elif sma_50 and sma_20 < sma_50:
            result["trend_direction"] = "Downtrend"
            result["trend_strength"] = "Moderate"
        else:
            result["trend_direction"] = "Sideways"
            result["trend_strength"] = "Weak"

    # --- Average correction cycle ---
    if significant_drawdowns:
        avg_months_between = round((n_days / len(significant_drawdowns)) / 21, 1)
        result["avg_correction_cycle_months"] = avg_months_between

    return result
```

## File: src/api/__init__.py
```python

```

## File: src/api/analysis_routes.py
```python
"""
Analysis Routes — individual analysis endpoints for technical, fundamental, and news data.
"""
from fastapi import APIRouter, HTTPException
from src.agents.technical_agent import run_technical_analysis
from src.agents.fundamental_agent import run_fundamental_analysis
from src.agents.trend_agent import run_trend_analysis
from src.agents.news_agent import run_news_analysis
from src.services.moneycontrol_service import search_mc_news, get_mc_all_news

router = APIRouter(prefix="/analysis", tags=["Individual Analysis"])


@router.get("/technical/{ticker}")
async def get_technical(ticker: str, period: str = "5y"):
    """
    Get technical indicators and analysis for a stock.
    """
    try:
        result = run_technical_analysis(ticker, period=period)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/fundamental/{ticker}")
async def get_fundamental(ticker: str):
    """
    Get fundamental analysis for a stock.
    """
    try:
        result = run_fundamental_analysis(ticker)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/trend/{ticker}")
async def get_trend(ticker: str, period: str = "5y"):
    """
    Get long-term trend analysis for a stock.
    """
    try:
        result = run_trend_analysis(ticker, period=period)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/news/{ticker}")
async def get_news(ticker: str, days_back: int = 30):
    """
    Get news analysis and sentiment for a stock.
    """
    try:
        result = run_news_analysis(ticker, days_back=days_back)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/moneycontrol/{query}")
async def get_moneycontrol_news(query: str):
    """
    Search Moneycontrol news for a stock or commodity keyword.
    Returns matching articles from latest and business news.

    Examples: /analysis/moneycontrol/Reliance, /analysis/moneycontrol/Gold
    """
    try:
        results = search_mc_news(query)

        # If no specific matches, return all available news
        if not results:
            results = get_mc_all_news()
            return {
                "query": query,
                "matched": False,
                "message": f"No specific matches for '{query}'. Returning all available Moneycontrol news.",
                "articles": results[:20],
                "count": len(results[:20]),
            }

        return {
            "query": query,
            "matched": True,
            "articles": results,
            "count": len(results),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
```

## File: src/api/stock_routes.py
```python
"""
Stock Routes — API endpoints for stock analysis and research.
"""
import json
from fastapi import APIRouter, HTTPException
from src.agents.orchestrator import run_analysis
from src.agents.market_scanner import MarketScanner
from src.agents.research_agent import run_research, run_commodity_research
from src.data.database import SessionLocal, StockAnalysis

router = APIRouter(prefix="/stock", tags=["Stock Analysis"])


@router.post("/analyze/{ticker}")
async def analyze_stock(ticker: str):
    """
    Run a full stock analysis pipeline on a given ticker.

    Returns a complete report with technical, fundamental, trend,
    news analysis, a final BUY/HOLD/SELL recommendation,
    and Moneycontrol research for BUY/SELL recommendations.
    """
    try:
        report = run_analysis(ticker)

        if "error" in report:
            raise HTTPException(status_code=400, detail=report["error"])

        # Save to database
        _save_analysis(ticker, report)

        return report

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scan")
async def scan_market(tickers: list[str] = None):
    """
    Run the market scanner on a list of tickers.
    If no tickers provided, uses a default Indian stock universe.
    """
    if not tickers:
        tickers = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS"]

    try:
        scanner = MarketScanner(tickers)
        results = scanner.run_scan()
        return {"results": results, "count": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/research/{ticker}")
async def research_stock(ticker: str):
    """
    Run standalone Moneycontrol research for a stock ticker.
    Fetches Moneycontrol news, price data, and produces an LLM research brief
    with key developments and risks.
    """
    try:
        result = run_research(
            ticker=ticker,
            decision="RESEARCH",
            reasoning="Standalone research request",
        )
        return {
            "ticker": ticker,
            "research": result,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/research/commodity/{commodity}")
async def research_commodity(commodity: str):
    """
    Research a commodity using Moneycontrol news.
    Fetches relevant news and produces an LLM research brief.

    Examples: Gold, Silver, Crude Oil, Natural Gas, Copper
    """
    try:
        result = run_commodity_research(commodity)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _save_analysis(ticker: str, report: dict):
    """Save analysis results to the database."""
    db = SessionLocal()
    try:
        rec = report.get("recommendation", {})
        company = report.get("company", {})
        tech = report.get("technical", {})
        research = report.get("research")

        analysis = StockAnalysis(
            ticker=ticker,
            company_name=company.get("name"),
            industry=company.get("industry"),
            sector=company.get("sector"),
            technical_score=tech.get("score"),
            fundamental_score=report.get("fundamental", {}).get("score"),
            news_score=report.get("news", {}).get("score"),
            final_score=rec.get("final_score"),
            trend=tech.get("trend"),
            recommendation=rec.get("decision"),
            confidence=rec.get("confidence"),
            reasoning=rec.get("reasoning"),
            entry_price=str(rec.get("entry_price", "")),
            stop_loss=rec.get("stop_loss") if isinstance(rec.get("stop_loss"), (int, float)) else None,
            target_price=rec.get("target_price") if isinstance(rec.get("target_price"), (int, float)) else None,
            report_json=json.dumps(report, default=str),
            research_json=json.dumps(research, default=str) if research else None,
        )
        db.add(analysis)
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"Failed to save analysis: {e}")
    finally:
        db.close()
```

## File: src/data/__init__.py
```python

```

## File: src/data/database.py
```python
"""
Database — SQLAlchemy models and session management.
Supports SQLite (default) and PostgreSQL (via DATABASE_URL env var).
"""
import os
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker
from dotenv import load_dotenv

load_dotenv()

# Database configuration: use DATABASE_URL if set, otherwise default to SQLite
DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "test.db"
    )
    DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class ScanResult(Base):
    """Stores market scanner results."""
    __tablename__ = "scan_results"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    scan_date = Column(DateTime, default=datetime.utcnow)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_sentiment_score = Column(Float)
    final_opportunity_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)


class StockAnalysis(Base):
    """Stores individual stock analysis results."""
    __tablename__ = "stock_analyses"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    analysis_date = Column(DateTime, default=datetime.utcnow)
    company_name = Column(String)
    industry = Column(String)
    sector = Column(String)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_score = Column(Float)
    final_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)
    confidence = Column(Float)
    reasoning = Column(Text)
    entry_price = Column(String)
    stop_loss = Column(Float)
    target_price = Column(Float)
    report_json = Column(Text)  # Full report as JSON
    research_json = Column(Text)  # Post-decision research as JSON


class NewsArticle(Base):
    """Stores fetched news articles for reference / vector search."""
    __tablename__ = "news_articles"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True)
    title = Column(String)
    summary = Column(Text)
    source = Column(String)
    url = Column(String)
    publication_date = Column(String)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    sentiment = Column(String)


def init_db():
    """Initialize the database schema."""
    Base.metadata.create_all(bind=engine)
    print(f"Database initialized: {DATABASE_URL}")


def get_db():
    """Dependency for FastAPI — yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
```

## File: src/data/schemas.py
```python
"""
Pydantic models for structured outputs across the stock research system.
Used by agents, API routes, and the orchestrator.
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum


class RecommendationType(str, Enum):
    BUY = "BUY"
    HOLD = "HOLD"
    SELL = "SELL"


class TechnicalAnalysis(BaseModel):
    """Output of the Technical Analysis Agent."""
    trend: str = Field(description="Bullish, Bearish, or Sideways")
    score: float = Field(ge=0, le=10, description="Technical score 0-10")
    rsi: Optional[float] = Field(default=None, description="RSI (14-period)")
    macd_signal: Optional[str] = Field(default=None, description="Bullish crossover / Bearish crossover / Neutral")
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    bollinger_upper: Optional[float] = None
    bollinger_lower: Optional[float] = None
    atr: Optional[float] = Field(default=None, description="Average True Range")
    volume_trend: Optional[str] = None
    support: Optional[float] = None
    resistance: Optional[float] = None


class FundamentalAnalysis(BaseModel):
    """Output of the Fundamental Analysis Agent."""
    score: float = Field(ge=0, le=10, description="Fundamental score 0-10")
    pe_ratio: Optional[float] = None
    revenue_growth: Optional[float] = None
    net_profit_growth: Optional[float] = None
    roe: Optional[float] = Field(default=None, description="Return on Equity")
    debt_to_equity: Optional[float] = None
    free_cash_flow: Optional[float] = None
    operating_margin: Optional[float] = None
    promoter_holding: Optional[float] = None
    institutional_holding: Optional[float] = None
    summary: str = Field(default="", description="LLM-generated fundamental summary")


class TrendAnalysis(BaseModel):
    """Output of the Trend Analysis Agent."""
    cagr_5y: Optional[float] = Field(default=None, description="5-year CAGR percentage")
    historical_volatility: Optional[float] = None
    max_drawdown: Optional[float] = None
    trend_direction: str = Field(default="unknown", description="Uptrend / Downtrend / Sideways")
    trend_strength: Optional[str] = Field(default=None, description="Strong / Moderate / Weak")
    summary: str = Field(default="", description="LLM-generated trend summary")


class NewsSentiment(BaseModel):
    """Output of the News Analysis Agent."""
    sentiment: str = Field(description="Bullish / Bearish / Neutral")
    score: float = Field(ge=0, le=10, description="News sentiment score 0-10")
    positive_count: int = 0
    negative_count: int = 0
    neutral_count: int = 0
    key_headlines: List[str] = Field(default_factory=list)
    catalysts: List[str] = Field(default_factory=list, description="Key events driving sentiment")
    summary: str = Field(default="", description="LLM-generated news summary")


class Recommendation(BaseModel):
    """Output of the Decision Agent."""
    decision: RecommendationType
    confidence: float = Field(ge=0, le=100, description="Confidence percentage")
    entry_price: Optional[str] = Field(default=None, description="Suggested entry range")
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    reasoning: str = Field(default="", description="LLM-generated reasoning")
    final_score: float = Field(ge=0, le=10, description="Weighted aggregate score")


class ResearchBrief(BaseModel):
    """Output of the Research Agent — post-decision Moneycontrol research."""
    moneycontrol_news: List[dict] = Field(default_factory=list, description="Relevant Moneycontrol news articles")
    mc_price_data: Optional[dict] = Field(default=None, description="Moneycontrol price data if available")
    key_developments: List[str] = Field(default_factory=list, description="Key recent developments")
    risks: List[str] = Field(default_factory=list, description="Key risks for the investor")
    research_summary: str = Field(default="", description="LLM-synthesized research brief")


class CompanyOverview(BaseModel):
    """Basic company info."""
    ticker: str
    name: str = "Unknown"
    industry: str = "Unknown"
    sector: str = "Unknown"
    market_cap: Optional[float] = None


class StockReport(BaseModel):
    """Complete stock analysis report — the top-level output."""
    company: CompanyOverview
    technical: TechnicalAnalysis
    fundamental: FundamentalAnalysis
    trend: TrendAnalysis
    news: NewsSentiment
    recommendation: Recommendation
    research: Optional[ResearchBrief] = Field(default=None, description="Post-decision Moneycontrol research (BUY/SELL only)")
```

## File: src/data/vector_store.py
```python
"""
Vector Store — ChromaDB-based vector database for news embeddings.
Replaces the previous FAISS implementation.
Uses sentence-transformers for embedding generation.
"""
import os

try:
    import chromadb
    from chromadb.config import Settings

    HAS_CHROMADB = True
except ImportError:
    HAS_CHROMADB = False

CHROMA_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "chroma_data"
)


class VectorStore:
    """
    ChromaDB-powered vector store for semantic search of financial news.
    Uses sentence-transformers embeddings via ChromaDB's built-in embedding function.
    """

    def __init__(self, collection_name: str = "financial_news"):
        if not HAS_CHROMADB:
            raise ImportError(
                "chromadb is not installed. Run: pip install chromadb sentence-transformers"
            )

        self.client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def add_documents(self, documents: list, metadatas: list = None, ids: list = None):
        """
        Add text documents to the vector store.

        Args:
            documents: List of text strings to embed and store
            metadatas: Optional list of metadata dicts for each document
            ids: Optional list of unique IDs (auto-generated if not provided)
        """
        if not ids:
            existing_count = self.collection.count()
            ids = [f"doc_{existing_count + i}" for i in range(len(documents))]

        self.collection.add(
            documents=documents,
            metadatas=metadatas or [{}] * len(documents),
            ids=ids,
        )

    def search(self, query: str, k: int = 5) -> list:
        """
        Search for the most semantically similar documents.

        Args:
            query: Search query text
            k: Number of results to return

        Returns:
            List of dicts with 'document', 'metadata', and 'distance'
        """
        results = self.collection.query(
            query_texts=[query],
            n_results=k,
        )

        output = []
        if results and results["documents"]:
            for i in range(len(results["documents"][0])):
                output.append({
                    "document": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else None,
                })
        return output

    def add_news_articles(self, articles: list, ticker: str):
        """
        Convenience method to add news articles to the store.

        Args:
            articles: List of article dicts with 'title' and 'summary' keys
            ticker: Stock ticker for metadata tagging
        """
        documents = []
        metadatas = []
        ids = []

        existing_count = self.collection.count()
        for i, article in enumerate(articles):
            text = f"{article.get('title', '')}. {article.get('summary', '')}"
            documents.append(text)
            metadatas.append({
                "ticker": ticker,
                "source": article.get("source", ""),
                "url": article.get("url", ""),
                "date": article.get("publication_date", ""),
            })
            ids.append(f"news_{ticker}_{existing_count + i}")

        if documents:
            self.add_documents(documents, metadatas, ids)

    def get_relevant_news(self, query: str, ticker: str = None, k: int = 5) -> list:
        """
        Search for relevant news articles, optionally filtered by ticker.

        Args:
            query: Search query
            ticker: Optional ticker filter
            k: Number of results

        Returns:
            List of relevant article dicts
        """
        where_filter = {"ticker": ticker} if ticker else None

        results = self.collection.query(
            query_texts=[query],
            n_results=k,
            where=where_filter,
        )

        output = []
        if results and results["documents"]:
            for i in range(len(results["documents"][0])):
                output.append({
                    "document": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else None,
                })
        return output

    @property
    def count(self) -> int:
        """Return total number of documents in the store."""
        return self.collection.count()


if __name__ == "__main__":
    store = VectorStore()
    print(f"ChromaDB Vector Store initialized at {CHROMA_DB_PATH}")
    print(f"Total documents: {store.count}")
```

## File: src/main.py
```python
"""
Stock Research AI — FastAPI Application Entry Point
Serves the stock analysis API on Uvicorn.
"""
import sys
import codecs

# Fix for Windows 'charmap' encoding errors during logging/printing special chars
if sys.stdout and hasattr(sys.stdout, 'encoding') and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'xmlcharrefreplace')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'xmlcharrefreplace')

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from src.api.stock_routes import router as stock_router
from src.api.analysis_routes import router as analysis_router
from src.data.database import init_db

app = FastAPI(
    title="Stock Research AI",
    description=(
        "AI-powered stock research system that analyzes stocks using "
        "fundamentals, technical indicators, trend analysis, and news sentiment. "
        "Provides BUY/HOLD/SELL recommendations with detailed reasoning."
    ),
    version="1.0.0",
)

# CORS middleware for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(stock_router)
app.include_router(analysis_router)


@app.on_event("startup")
def on_startup():
    """Initialize database on application startup."""
    init_db()


@app.get("/")
async def root():
    return {
        "message": "Stock Research AI API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "full_analysis": "POST /stock/analyze/{ticker}",
            "market_scan": "POST /stock/scan",
            "stock_research": "POST /stock/research/{ticker}",
            "commodity_research": "POST /stock/research/commodity/{commodity}",
            "technical": "GET /analysis/technical/{ticker}",
            "fundamental": "GET /analysis/fundamental/{ticker}",
            "trend": "GET /analysis/trend/{ticker}",
            "news": "GET /analysis/news/{ticker}",
            "moneycontrol_news": "GET /analysis/moneycontrol/{query}",
        },
    }


@app.get("/health")
async def health_check():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.main:app", host="127.0.0.1", port=8000, reload=True)
```

## File: src/services/__init__.py
```python

```

## File: src/services/fundamentals_service.py
```python
"""
Fundamentals Service — retrieves company financials.
Primary: yfinance | Secondary: Financial Modeling Prep (FMP)
"""
import os
import yfinance as yf
import httpx
from dotenv import load_dotenv

load_dotenv()

FMP_API_KEY = os.getenv("FMP_API_KEY", "")
FMP_BASE = "https://financialmodelingprep.com/api/v3"


def get_fundamentals_yfinance(ticker: str) -> dict:
    """
    Retrieve company fundamentals via yfinance.
    """
    stock = yf.Ticker(ticker)
    info = stock.info

    def _get(key, default=None):
        return info.get(key, default)

    return {
        "long_name": _get("longName", "Unknown"),
        "industry": _get("industry", "Unknown"),
        "sector": _get("sector", "Unknown"),
        "market_cap": _get("marketCap"),
        "pe_ratio": _get("trailingPE") or _get("forwardPE"),
        "revenue": _get("totalRevenue"),
        "revenue_growth": _get("revenueGrowth"),
        "earnings_growth": _get("earningsGrowth"),
        "earnings_per_share": _get("trailingEps") or _get("forwardEps"),
        "profit_margin": _get("profitMargins"),
        "operating_margin": _get("operatingMargins"),
        "roe": _get("returnOnEquity"),
        "debt_to_equity": _get("debtToEquity"),
        "free_cash_flow": _get("freeCashflow"),
        "dividend_yield": _get("dividendYield"),
        "book_value": _get("bookValue"),
    }


def get_fundamentals_fmp(ticker: str) -> dict:
    """
    Retrieve company profile and financial ratios from Financial Modeling Prep.
    Requires FMP_API_KEY in .env.
    """
    if not FMP_API_KEY:
        return {"error": "FMP_API_KEY not configured"}

    try:
        profile_resp = httpx.get(
            f"{FMP_BASE}/profile/{ticker}",
            params={"apikey": FMP_API_KEY},
            timeout=15,
        )
        profile = profile_resp.json()

        ratios_resp = httpx.get(
            f"{FMP_BASE}/ratios/{ticker}",
            params={"apikey": FMP_API_KEY, "limit": 1},
            timeout=15,
        )
        ratios = ratios_resp.json()

        result = {}
        if profile and isinstance(profile, list) and len(profile) > 0:
            p = profile[0]
            result.update({
                "long_name": p.get("companyName"),
                "industry": p.get("industry"),
                "sector": p.get("sector"),
                "market_cap": p.get("mktCap"),
                "description": p.get("description"),
            })
        if ratios and isinstance(ratios, list) and len(ratios) > 0:
            r = ratios[0]
            result.update({
                "pe_ratio": r.get("peRatioTTM") or r.get("priceEarningsRatio"),
                "roe": r.get("returnOnEquity"),
                "debt_to_equity": r.get("debtEquityRatio"),
                "operating_margin": r.get("operatingProfitMargin"),
            })
        return result

    except Exception as e:
        return {"error": str(e)}


def get_company_fundamentals(ticker: str) -> dict:
    """
    Unified fundamentals fetcher. Uses yfinance as primary, enriches with FMP if available.
    """
    data = get_fundamentals_yfinance(ticker)

    # Enrich with FMP if key is available
    if FMP_API_KEY:
        fmp_data = get_fundamentals_fmp(ticker)
        if "error" not in fmp_data:
            # Fill in any missing fields from FMP
            for key, value in fmp_data.items():
                if key not in data or data[key] is None:
                    data[key] = value

    return data
```

## File: src/services/market_data_service.py
```python
"""
Market Data Service — fetches historical prices and real-time quotes.
Primary: yfinance | Secondary: Alpha Vantage API
"""
import os
import yfinance as yf
import pandas as pd
import httpx
from dotenv import load_dotenv

load_dotenv()

ALPHA_VANTAGE_KEY = os.getenv("ALPHA_VANTAGE_API_KEY", "")
ALPHA_VANTAGE_BASE = "https://www.alphavantage.co/query"


def get_historical_prices(ticker: str, period: str = "5y") -> pd.DataFrame:
    """
    Retrieve historical OHLCV data via yfinance.

    Args:
        ticker: Stock ticker (e.g. 'AAPL', 'TCS.NS')
        period: Time range ('1y', '5y', 'max', etc.)

    Returns:
        DataFrame with columns: date, open, high, low, close, volume
    """
    stock = yf.Ticker(ticker)
    hist = stock.history(period=period)

    if hist.empty:
        return pd.DataFrame()

    hist.reset_index(inplace=True)
    hist.rename(columns={
        "Date": "date",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume"
    }, inplace=True)

    return hist[["date", "open", "high", "low", "close", "volume"]]


def get_real_time_quote(ticker: str) -> dict:
    """
    Get the latest quote for a stock via yfinance.
    """
    stock = yf.Ticker(ticker)
    info = stock.info
    return {
        "current_price": info.get("currentPrice") or info.get("regularMarketPrice"),
        "previous_close": info.get("previousClose"),
        "day_high": info.get("dayHigh"),
        "day_low": info.get("dayLow"),
        "volume": info.get("volume"),
        "market_cap": info.get("marketCap"),
    }


def get_alpha_vantage_daily(ticker: str) -> dict:
    """
    Fetch daily price series from Alpha Vantage (fallback / enrichment).
    Requires ALPHA_VANTAGE_API_KEY in .env.
    """
    if not ALPHA_VANTAGE_KEY:
        return {"error": "ALPHA_VANTAGE_API_KEY not configured"}

    params = {
        "function": "TIME_SERIES_DAILY",
        "symbol": ticker,
        "apikey": ALPHA_VANTAGE_KEY,
        "outputsize": "compact",
    }
    try:
        resp = httpx.get(ALPHA_VANTAGE_BASE, params=params, timeout=15)
        return resp.json()
    except Exception as e:
        return {"error": str(e)}
```

## File: src/services/moneycontrol_service.py
```python
"""
Moneycontrol Service — wraps the moneycontrol-api library.
Fetches business news, latest news, and basic stock prices from Moneycontrol.com.

Note: This is an unofficial scraping-based library. All calls are wrapped
in try/except and treated as supplementary data sources.
"""

try:
    from moneycontrol import moneycontrol_api as mc

    HAS_MONEYCONTROL = True
except ImportError:
    HAS_MONEYCONTROL = False


# --- Mapping from NSE/BSE tickers to Moneycontrol shorthands ---
# Moneycontrol uses its own internal symbols that differ from exchange tickers.
# This map covers common Indian stocks; extend as needed.
MC_SYMBOL_MAP = {
    "RELIANCE.NS": "RI",
    "RELIANCE.BO": "RI",
    "TCS.NS": "TCS",
    "TCS.BO": "TCS",
    "HDFCBANK.NS": "HDF01",
    "HDFCBANK.BO": "HDF01",
    "INFY.NS": "IT",
    "INFY.BO": "IT",
    "ITC.NS": "ITC",
    "ITC.BO": "ITC",
    "SBIN.NS": "SBI",
    "SBIN.BO": "SBI",
    "BHARTIARTL.NS": "BA08",
    "ICICIBANK.NS": "ICI02",
    "KOTAKBANK.NS": "KB",
    "LT.NS": "LT",
    "HINDUNILVR.NS": "HU",
    "WIPRO.NS": "WI",
    "AXISBANK.NS": "AB16",
    "BAJFINANCE.NS": "BAF",
    "MARUTI.NS": "MS24",
    "TATAMOTORS.NS": "TM03",
    "TATASTEEL.NS": "TS01",
    "SUNPHARMA.NS": "SP06",
    "ADANIENT.NS": "AE13",
    "HCLTECH.NS": "HC",
    "NTPC.NS": "NTP",
    "POWERGRID.NS": "PG06",
    "ULTRACEMCO.NS": "UC",
    "ASIANPAINT.NS": "AP31",
}


def _resolve_mc_symbol(ticker: str) -> str:
    """
    Convert an exchange ticker (e.g., 'TCS.NS') to a Moneycontrol shorthand.
    Falls back to stripping the exchange suffix.
    """
    if ticker in MC_SYMBOL_MAP:
        return MC_SYMBOL_MAP[ticker]
    # Fallback: strip .NS / .BO suffix and try as-is
    return ticker.replace(".NS", "").replace(".BO", "")


def get_mc_latest_news() -> list:
    """
    Fetch latest news headlines from Moneycontrol.

    Returns:
        list of dicts with keys: title, link, date, news_type
    """
    if not HAS_MONEYCONTROL:
        return []

    try:
        raw = mc.get_latest_news()
        if not raw:
            return []

        # Normalize to a consistent format
        if isinstance(raw, dict):
            raw = [raw]

        articles = []
        for item in raw:
            articles.append({
                "title": item.get("Title:", "") or item.get("title", ""),
                "link": item.get("Link:", "") or item.get("link", ""),
                "date": item.get("Date:", "") or item.get("date", ""),
                "news_type": item.get("NewsType:", "") or item.get("news_type", "Latest News"),
                "source": "Moneycontrol",
            })
        return articles
    except Exception as e:
        print(f"[MoneycontrolService] get_latest_news error: {e}")
        return []


def get_mc_business_news() -> list:
    """
    Fetch business news headlines from Moneycontrol.

    Returns:
        list of dicts with keys: title, link, date, news_type
    """
    if not HAS_MONEYCONTROL:
        return []

    try:
        raw = mc.get_business_news()
        if not raw:
            return []

        if isinstance(raw, dict):
            raw = [raw]

        articles = []
        for item in raw:
            articles.append({
                "title": item.get("Title:", "") or item.get("title", ""),
                "link": item.get("Link:", "") or item.get("link", ""),
                "date": item.get("Date:", "") or item.get("date", ""),
                "news_type": item.get("NewsType:", "") or item.get("news_type", "Business News"),
                "source": "Moneycontrol",
            })
        return articles
    except Exception as e:
        print(f"[MoneycontrolService] get_business_news error: {e}")
        return []


def get_mc_all_news() -> list:
    """
    Fetch both latest and business news from Moneycontrol, combined.
    """
    latest = get_mc_latest_news()
    business = get_mc_business_news()

    # Deduplicate by title
    seen = set()
    combined = []
    for article in latest + business:
        title = article.get("title", "")
        if title and title not in seen:
            seen.add(title)
            combined.append(article)

    return combined


def get_mc_price(ticker: str) -> dict:
    """
    Fetch basic price data from Moneycontrol for a given ticker.

    Args:
        ticker: Exchange ticker (e.g., 'TCS.NS') — auto-resolved to MC shorthand.

    Returns:
        dict with price data, or error info if unavailable.
    """
    if not HAS_MONEYCONTROL:
        return {"error": "moneycontrol-api not installed"}

    mc_symbol = _resolve_mc_symbol(ticker)

    try:
        raw = mc.get_basic_price(mc_symbol)
        if not raw:
            return {"error": f"No price data for symbol: {mc_symbol}"}

        return {
            "symbol": mc_symbol,
            "ticker": ticker,
            "price_data": raw,
            "source": "Moneycontrol",
        }
    except Exception as e:
        return {"error": f"Price fetch failed for {mc_symbol}: {e}"}


def search_mc_news(query: str) -> list:
    """
    Search Moneycontrol news for articles matching a query keyword.
    Fetches all available news and filters by keyword match on title.

    Args:
        query: Search keyword (stock name, commodity, etc.)

    Returns:
        list of matching article dicts
    """
    all_news = get_mc_all_news()
    query_lower = query.lower()

    # Also search for common variations
    search_terms = [query_lower]
    # Strip exchange suffixes for broader matching
    clean = query_lower.replace(".ns", "").replace(".bo", "")
    if clean != query_lower:
        search_terms.append(clean)

    matches = []
    for article in all_news:
        title = (article.get("title", "") or "").lower()
        if any(term in title for term in search_terms):
            matches.append(article)

    return matches


def get_mc_news_for_ticker(ticker: str) -> list:
    """
    Convenience: get Moneycontrol news articles relevant to a specific ticker.
    Normalizes output format to match the news_service article schema.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS')

    Returns:
        list of article dicts with: title, summary, source, url, publication_date
    """
    # Try searching by ticker and by company name
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    articles = search_mc_news(clean_name)

    # Convert to the standard article format used by news_service
    normalized = []
    for a in articles:
        normalized.append({
            "title": a.get("title", ""),
            "summary": "",  # Moneycontrol API only provides titles
            "source": "Moneycontrol",
            "url": a.get("link", ""),
            "publication_date": a.get("date", ""),
        })

    return normalized
```

## File: src/services/news_service.py
```python
"""
News Service — fetches financial news for a given stock.
Primary: Finnhub | Secondary: NewsAPI | Tertiary: Moneycontrol | Fallback: yfinance
"""
import os
from datetime import datetime, timedelta
import yfinance as yf
import httpx
from dotenv import load_dotenv
from src.services.moneycontrol_service import get_mc_news_for_ticker

load_dotenv()

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")


def get_news_finnhub(ticker: str, days_back: int = 30) -> list:
    """
    Fetch company news from Finnhub.
    """
    if not FINNHUB_API_KEY:
        return []

    today = datetime.now().strftime("%Y-%m-%d")
    from_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        resp = httpx.get(
            "https://finnhub.io/api/v1/company-news",
            params={
                "symbol": ticker.replace(".NS", "").replace(".BO", ""),
                "from": from_date,
                "to": today,
                "token": FINNHUB_API_KEY,
            },
            timeout=15,
        )
        articles = resp.json()
        if not isinstance(articles, list):
            return []

        return [
            {
                "title": a.get("headline", ""),
                "summary": a.get("summary", ""),
                "source": a.get("source", ""),
                "url": a.get("url", ""),
                "publication_date": datetime.fromtimestamp(
                    a.get("datetime", 0)
                ).strftime("%Y-%m-%d %H:%M:%S"),
            }
            for a in articles[:20]  # Limit to 20 articles
        ]
    except Exception:
        return []


def get_news_newsapi(query: str, days_back: int = 30) -> list:
    """
    Fetch news articles from NewsAPI.
    """
    if not NEWS_API_KEY:
        return []

    from_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        resp = httpx.get(
            "https://newsapi.org/v2/everything",
            params={
                "q": f"{query} stock",
                "from": from_date,
                "sortBy": "relevancy",
                "pageSize": 20,
                "apiKey": NEWS_API_KEY,
            },
            timeout=15,
        )
        data = resp.json()
        articles = data.get("articles", [])

        return [
            {
                "title": a.get("title", ""),
                "summary": a.get("description", ""),
                "source": a.get("source", {}).get("name", ""),
                "url": a.get("url", ""),
                "publication_date": a.get("publishedAt", ""),
            }
            for a in articles
        ]
    except Exception:
        return []


def get_news_yfinance(ticker: str, days_back: int = 30) -> list:
    """
    Fallback: fetch news from yfinance.
    """
    stock = yf.Ticker(ticker)
    news = stock.news
    cutoff = datetime.now() - timedelta(days=days_back)

    results = []
    for item in news:
        try:
            pub_date = datetime.fromtimestamp(item.get("providerPublishTime", 0))
            if pub_date >= cutoff:
                results.append({
                    "title": item.get("title", ""),
                    "summary": item.get("summary", ""),
                    "source": item.get("publisher", ""),
                    "url": item.get("link", ""),
                    "publication_date": pub_date.strftime("%Y-%m-%d %H:%M:%S"),
                })
        except Exception:
            continue
    return results


def get_company_news(ticker: str, days_back: int = 30) -> list:
    """
    Unified news fetcher. Tries Finnhub → NewsAPI → Moneycontrol → yfinance fallback.
    """
    # Try Finnhub first
    articles = get_news_finnhub(ticker, days_back)
    if articles:
        return articles

    # Try NewsAPI
    # Use a cleaner query string (strip exchange suffix)
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    articles = get_news_newsapi(clean_name, days_back)
    if articles:
        return articles

    # Try Moneycontrol
    articles = get_mc_news_for_ticker(ticker)
    if articles:
        return articles

    # Fallback to yfinance
    return get_news_yfinance(ticker, days_back)
```

## File: src/utils/__init__.py
```python

```

## File: tests/__init__.py
```python

```
