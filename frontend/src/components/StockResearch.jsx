import { useState } from 'react';
import { Search, Loader2, BrainCircuit, ShieldAlert } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

function StockResearch() {
  const [ticker, setTicker] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  const research = async (e) => {
    e.preventDefault();
    if (!ticker.trim()) return;
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const result = await api.stockResearch(ticker.trim().toUpperCase());
      setData(result);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const research_obj = data?.research || data;

  return (
    <div>
      <form onSubmit={research} className="search-form glass-card">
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
          {loading ? <Loader2 className="animate-spin" size={20} /> : 'Research'}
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
          <p>Pulling Moneycontrol research for {ticker.toUpperCase()}... (~30–60s)</p>
        </div>
      )}

      {!loading && data && (
        <section className="glass-card research-section animate-fade-in">
          <div className="card-header">
            <BrainCircuit size={20} color="var(--success)" />
            <h3>Research Brief — {data.ticker || ticker.toUpperCase()}</h3>
          </div>
          {research_obj?.research_summary && (
            <div className="markdown-content">
              <p>{research_obj.research_summary}</p>
            </div>
          )}
          <div className="developments-grid">
            {research_obj?.key_developments?.length > 0 && (
              <div className="dev-column">
                <h4>Key Developments</h4>
                <ul>
                  {research_obj.key_developments.map((d, i) => (
                    <li key={i}>{d}</li>
                  ))}
                </ul>
              </div>
            )}
            {research_obj?.risks?.length > 0 && (
              <div className="dev-column">
                <h4>Identified Risks</h4>
                <ul className="risks-list">
                  {research_obj.risks.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
          {!research_obj?.research_summary && !research_obj?.key_developments && (
            <pre className="raw-json">{JSON.stringify(data, null, 2)}</pre>
          )}
        </section>
      )}
    </div>
  );
}

export default StockResearch;
