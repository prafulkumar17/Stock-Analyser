import { useState } from 'react';
import { Search, Loader2, TrendingUp, TrendingDown, Minus, ShieldAlert, BarChart3, Newspaper, BrainCircuit } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

function FullAnalysis() {
  const [ticker, setTicker] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [report, setReport] = useState(null);

  const analyze = async (e) => {
    e.preventDefault();
    if (!ticker.trim()) return;
    setLoading(true);
    setError(null);
    setReport(null);
    try {
      const data = await api.fullAnalysis(ticker.trim().toUpperCase());
      setReport(data);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const decisionColor = (d) =>
    d === 'BUY' ? 'var(--success)' : d === 'SELL' ? 'var(--danger)' : 'var(--warning)';
  const decisionIcon = (d) => {
    if (d === 'BUY') return <TrendingUp size={24} color="var(--success)" />;
    if (d === 'SELL') return <TrendingDown size={24} color="var(--danger)" />;
    return <Minus size={24} color="var(--warning)" />;
  };

  return (
    <div>
      <form onSubmit={analyze} className="search-form glass-card">
        <div className="search-input-wrapper">
          <Search className="search-icon" size={20} />
          <input
            type="text"
            placeholder="Enter Ticker (e.g. RELIANCE.NS)"
            value={ticker}
            onChange={(e) => setTicker(e.target.value)}
            className="search-input"
          />
        </div>
        <button type="submit" className="search-btn" disabled={loading || !ticker}>
          {loading ? <Loader2 className="animate-spin" size={20} /> : 'Analyze'}
        </button>
      </form>

      {error && (
        <div className="error-message glass-card animate-fade-in">
          <ShieldAlert color="var(--danger)" />
          <p>{error}</p>
        </div>
      )}

      {loading && (
        <div className="loading-state animate-fade-in">
          <div className="pulse-circle"></div>
          <p>Running comprehensive market analysis... (~30–120s)</p>
        </div>
      )}

      {report && !loading && (
        <main className="dashboard animate-fade-in" style={{ animationDelay: '0.2s' }}>
          {report.decision && report.company_info && (
            <section
              className="glass-card hero-section"
              style={{ borderTop: `4px solid ${decisionColor(report.decision.decision)}` }}
            >
              <div className="company-header">
                <div>
                  <h2 className="ticker">{report.company_info.ticker}</h2>
                  <span className="company-name">
                    {report.company_info.name} • {report.company_info.sector}
                  </span>
                </div>
                <div className="price-tag">
                  <span className="currency">{report.company_info.currency}</span>
                  <span className="price">
                    {report.company_info.current_price?.toLocaleString() || '--'}
                  </span>
                </div>
              </div>

              <div className="decision-banner">
                <div className="decision-wrapper">
                  {decisionIcon(report.decision.decision)}
                  <h1 style={{ color: decisionColor(report.decision.decision) }}>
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
                    <span style={{ color: 'var(--success)' }}>
                      {report.decision.target_price || '--'}
                    </span>
                  </div>
                  <div className="level">
                    <label>Stop Loss</label>
                    <span style={{ color: 'var(--danger)' }}>
                      {report.decision.stop_loss || '--'}
                    </span>
                  </div>
                </div>
              </div>
            </section>
          )}

          <div className="metrics-grid">
            {report.fundamental && (
              <section className="glass-card metric-card">
                <div className="card-header">
                  <BarChart3 size={20} color="var(--accent-primary)" />
                  <h3>Fundamentals</h3>
                </div>
                <div className="metric-score">
                  Score: {report.fundamental.score?.toFixed(1) ?? '--'}/10
                </div>
                <div className="stats-list">
                  <div className="stat">
                    <label>P/E Ratio</label>
                    <span>{report.fundamental.pe_ratio?.toFixed(2) || 'N/A'}</span>
                  </div>
                  <div className="stat">
                    <label>ROE</label>
                    <span>{((report.fundamental.roe || 0) * 100).toFixed(2)}%</span>
                  </div>
                  <div className="stat">
                    <label>Debt/Eq</label>
                    <span>{report.fundamental.debt_equity?.toFixed(2) || 'N/A'}</span>
                  </div>
                </div>
              </section>
            )}

            {report.technical && (
              <section className="glass-card metric-card">
                <div className="card-header">
                  <TrendingUp size={20} color="var(--accent-primary)" />
                  <h3>Technical</h3>
                </div>
                <div className="metric-score">
                  Score: {report.technical.score?.toFixed(1) ?? '--'}/10
                </div>
                <div className="stats-list">
                  <div className="stat">
                    <label>RSI</label>
                    <span>{report.technical.rsi?.toFixed(2) ?? '--'}</span>
                  </div>
                  <div className="stat">
                    <label>Trend</label>
                    <span>{report.technical.trend ?? '--'}</span>
                  </div>
                  <div className="stat">
                    <label>MACD</label>
                    <span>{report.technical.macd_signal ?? '--'}</span>
                  </div>
                </div>
              </section>
            )}

            {report.news && (
              <section className="glass-card metric-card">
                <div className="card-header">
                  <Newspaper size={20} color="var(--accent-primary)" />
                  <h3>News Sentiment</h3>
                </div>
                <div className="metric-score">
                  Score: {report.news.sentiment_score?.toFixed(1) ?? '--'}/10
                </div>
                <p className="news-summary">{report.news.summary}</p>
              </section>
            )}
          </div>

          {report.research && (
            <section
              className="glass-card research-section animate-fade-in"
              style={{ animationDelay: '0.4s' }}
            >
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
                      {report.research.key_developments.map((d, i) => (
                        <li key={i}>{d}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {report.research.risks?.length > 0 && (
                  <div className="dev-column">
                    <h4>Identified Risks</h4>
                    <ul className="risks-list">
                      {report.research.risks.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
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

export default FullAnalysis;
