import { useState } from 'react';
import { Search, Loader2, Newspaper, ShieldAlert, ExternalLink } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

function NewsSearch() {
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  const search = async (e) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const result = await api.moneycontrolNews(query.trim());
      setData(result);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <form onSubmit={search} className="search-form glass-card">
        <div className="search-input-wrapper">
          <Search className="search-icon" size={20} />
          <input
            type="text"
            placeholder="Search news (e.g. Reliance, Gold, RBI, Sensex)"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="search-input"
          />
        </div>
        <button type="submit" className="search-btn" disabled={loading || !query}>
          {loading ? <Loader2 className="animate-spin" size={20} /> : 'Search'}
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
          <p>Searching Moneycontrol...</p>
        </div>
      )}

      {!loading && data && (
        <section className="glass-card animate-fade-in">
          <div className="card-header">
            <Newspaper size={20} color="var(--accent-primary)" />
            <h3>
              {data.matched ? 'Matches' : 'Latest News'} for "{data.query}"
              <span className="muted-count"> · {data.count} article(s)</span>
            </h3>
          </div>
          {!data.matched && data.message && (
            <p className="hint">{data.message}</p>
          )}
          {data.articles?.length > 0 ? (
            <ul className="news-list">
              {data.articles.map((a, i) => (
                <li key={i} className="news-item">
                  <a href={a.link} target="_blank" rel="noreferrer" className="news-link">
                    <ExternalLink size={14} />
                    <span>{a.title}</span>
                  </a>
                  {a.date && <span className="news-meta">{a.date}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <p>No articles returned.</p>
          )}
        </section>
      )}
    </div>
  );
}

export default NewsSearch;
