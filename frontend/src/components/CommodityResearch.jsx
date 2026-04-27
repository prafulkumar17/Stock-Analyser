import { useState } from 'react';
import { Loader2, Coins, ShieldAlert, BrainCircuit } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

const COMMODITIES = ['Gold', 'Silver', 'Crude Oil', 'Natural Gas', 'Copper'];

function CommodityResearch() {
  const [commodity, setCommodity] = useState(COMMODITIES[0]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  const research = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const result = await api.commodityResearch(commodity);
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
      <form onSubmit={research} className="glass-card scanner-form">
        <label className="scanner-label">
          <Coins size={18} color="var(--accent-primary)" />
          <span>Commodity</span>
        </label>
        <div className="commodity-row">
          <select
            value={commodity}
            onChange={(e) => setCommodity(e.target.value)}
            className="select-input"
          >
            {COMMODITIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <button type="submit" className="search-btn" disabled={loading}>
            {loading ? <Loader2 className="animate-spin" size={20} /> : 'Research'}
          </button>
        </div>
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
          <p>Researching {commodity}... (~30–60s)</p>
        </div>
      )}

      {!loading && data && (
        <section className="glass-card research-section animate-fade-in">
          <div className="card-header">
            <BrainCircuit size={20} color="var(--success)" />
            <h3>{commodity} Research Brief</h3>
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

export default CommodityResearch;
