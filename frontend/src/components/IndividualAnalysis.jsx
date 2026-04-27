import { useState } from 'react';
import { Search, Loader2, ShieldAlert, BarChart3, TrendingUp, Activity, Newspaper } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

const TABS = [
  { key: 'technical', label: 'Technical', icon: TrendingUp },
  { key: 'fundamental', label: 'Fundamental', icon: BarChart3 },
  { key: 'trend', label: 'Trend', icon: Activity },
  { key: 'news', label: 'News', icon: Newspaper },
];

function IndividualAnalysis() {
  const [ticker, setTicker] = useState('');
  const [activeTab, setActiveTab] = useState('technical');
  const [results, setResults] = useState({});
  const [loading, setLoading] = useState({});
  const [error, setError] = useState({});

  const fetchTab = async (tabKey, tickerOverride) => {
    const t = (tickerOverride ?? ticker).trim().toUpperCase();
    if (!t) {
      setError((s) => ({ ...s, [tabKey]: 'Enter a ticker first.' }));
      return;
    }
    setLoading((s) => ({ ...s, [tabKey]: true }));
    setError((s) => ({ ...s, [tabKey]: null }));
    try {
      let data;
      if (tabKey === 'technical') data = await api.technical(t);
      else if (tabKey === 'fundamental') data = await api.fundamental(t);
      else if (tabKey === 'trend') data = await api.trend(t);
      else if (tabKey === 'news') data = await api.news(t);
      setResults((s) => ({ ...s, [tabKey]: { data, ticker: t } }));
    } catch (err) {
      setError((s) => ({ ...s, [tabKey]: apiErrorMessage(err) }));
    } finally {
      setLoading((s) => ({ ...s, [tabKey]: false }));
    }
  };

  const onSubmit = (e) => {
    e.preventDefault();
    fetchTab(activeTab);
  };

  const switchTab = (k) => {
    setActiveTab(k);
    if (!results[k] && ticker.trim()) fetchTab(k);
  };

  const renderValue = (v) => {
    if (v == null) return '--';
    if (typeof v === 'number') return Number.isInteger(v) ? v : v.toFixed(4);
    if (typeof v === 'string') return v;
    if (Array.isArray(v))
      return (
        <ul className="value-list">
          {v.map((x, i) => (
            <li key={i}>{typeof x === 'object' ? JSON.stringify(x) : String(x)}</li>
          ))}
        </ul>
      );
    return JSON.stringify(v);
  };

  const renderResult = (tabKey) => {
    const r = results[tabKey];
    if (!r) return null;
    const { data } = r;
    if (data?.error) {
      return <div className="error-message glass-card"><p>{data.error}</p></div>;
    }
    if (tabKey === 'news') {
      return (
        <section className="glass-card animate-fade-in">
          <h3>News Sentiment — {r.ticker}</h3>
          <div className="stats-list">
            <div className="stat"><label>Sentiment</label><span>{data.sentiment ?? '--'}</span></div>
            <div className="stat"><label>Score</label><span>{data.score?.toFixed(1) ?? '--'}/10</span></div>
            <div className="stat"><label>Positive</label><span>{data.positive_count ?? '--'}</span></div>
            <div className="stat"><label>Neutral</label><span>{data.neutral_count ?? '--'}</span></div>
            <div className="stat"><label>Negative</label><span>{data.negative_count ?? '--'}</span></div>
          </div>
          {data.summary && <p style={{ marginTop: '1rem' }}>{data.summary}</p>}
          {data.key_headlines?.length > 0 && (
            <>
              <h4 style={{ marginTop: '1.5rem' }}>Top Headlines</h4>
              <ul>
                {data.key_headlines.map((h, i) => (
                  <li key={i}>{h}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      );
    }
    const summary = data.summary;
    const otherKeys = Object.keys(data).filter((k) => k !== 'summary');
    return (
      <section className="glass-card animate-fade-in">
        <h3>
          {TABS.find((t) => t.key === tabKey)?.label} Analysis — {r.ticker}
        </h3>
        <div className="stats-list">
          {otherKeys.map((k) => (
            <div className="stat" key={k}>
              <label>{k.replace(/_/g, ' ')}</label>
              <span>{renderValue(data[k])}</span>
            </div>
          ))}
        </div>
        {summary && <p style={{ marginTop: '1rem' }}>{summary}</p>}
      </section>
    );
  };

  return (
    <div>
      <form onSubmit={onSubmit} className="search-form glass-card">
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
        <button type="submit" className="search-btn" disabled={loading[activeTab] || !ticker}>
          {loading[activeTab] ? <Loader2 className="animate-spin" size={20} /> : 'Fetch'}
        </button>
      </form>

      <div className="sub-tabs">
        {TABS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => switchTab(key)}
            className={`sub-tab ${activeTab === key ? 'active' : ''}`}
            type="button"
          >
            <Icon size={16} />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {error[activeTab] && (
        <div className="error-message glass-card animate-fade-in">
          <ShieldAlert color="var(--danger)" />
          <p>{error[activeTab]}</p>
        </div>
      )}

      {loading[activeTab] && (
        <div className="loading-state animate-fade-in">
          <div className="pulse-circle"></div>
          <p>Loading {activeTab} analysis...</p>
        </div>
      )}

      {!loading[activeTab] && renderResult(activeTab)}
    </div>
  );
}

export default IndividualAnalysis;
