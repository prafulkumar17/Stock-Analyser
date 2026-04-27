import { useMemo, useState } from 'react';
import { Loader2, ListChecks, ShieldAlert, ArrowDown, ArrowUp } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

const DEFAULT_TICKERS = `RELIANCE.NS
TCS.NS
HDFCBANK.NS
INFY.NS
ITC.NS`;

function WatchlistScanner() {
  const [raw, setRaw] = useState(DEFAULT_TICKERS);
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [sortBy, setSortBy] = useState('final_score');
  const [sortDir, setSortDir] = useState('desc');

  const parseTickers = (text) =>
    text
      .split(/[\s,]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);

  const scan = async (e) => {
    e.preventDefault();
    const tickers = parseTickers(raw);
    if (!tickers.length) {
      setError('Enter at least one ticker.');
      return;
    }
    setLoading(true);
    setError(null);
    setResults([]);
    try {
      const data = await api.scanMarket(tickers);
      setResults(data.results || []);
    } catch (err) {
      setError(apiErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const sorted = useMemo(() => {
    const arr = [...results];
    arr.sort((a, b) => {
      const av = a?.[sortBy] ?? -Infinity;
      const bv = b?.[sortBy] ?? -Infinity;
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      return sortDir === 'asc' ? av - bv : bv - av;
    });
    return arr;
  }, [results, sortBy, sortDir]);

  const toggleSort = (col) => {
    if (sortBy === col) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    else {
      setSortBy(col);
      setSortDir('desc');
    }
  };

  const sortIcon = (col) =>
    sortBy === col ? (sortDir === 'asc' ? <ArrowUp size={12} /> : <ArrowDown size={12} />) : null;

  const decisionColor = (d) =>
    d === 'BUY' ? 'var(--success)' : d === 'SELL' ? 'var(--danger)' : 'var(--warning)';

  return (
    <div>
      <form onSubmit={scan} className="glass-card scanner-form">
        <label className="scanner-label">
          <ListChecks size={18} color="var(--accent-primary)" />
          <span>Tickers (comma or newline separated)</span>
        </label>
        <textarea
          className="scanner-textarea"
          rows={5}
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          placeholder="RELIANCE.NS, TCS.NS, INFY.NS"
        />
        <div className="scanner-actions">
          <span className="scanner-count">{parseTickers(raw).length} ticker(s)</span>
          <button type="submit" className="search-btn" disabled={loading}>
            {loading ? <Loader2 className="animate-spin" size={20} /> : 'Scan'}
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
          <p>Scanning {parseTickers(raw).length} tickers... (~30s per ticker)</p>
        </div>
      )}

      {!loading && sorted.length > 0 && (
        <section className="glass-card results-section animate-fade-in">
          <div className="card-header">
            <ListChecks size={20} color="var(--accent-primary)" />
            <h3>Scan Results — {sorted.length} stocks</h3>
          </div>
          <div className="table-wrap">
            <table className="results-table">
              <thead>
                <tr>
                  <th onClick={() => toggleSort('ticker')}>Ticker {sortIcon('ticker')}</th>
                  <th onClick={() => toggleSort('final_score')}>Score {sortIcon('final_score')}</th>
                  <th onClick={() => toggleSort('decision')}>Verdict {sortIcon('decision')}</th>
                  <th onClick={() => toggleSort('confidence')}>Confidence {sortIcon('confidence')}</th>
                  <th onClick={() => toggleSort('trend')}>Trend {sortIcon('trend')}</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((row, i) => (
                  <tr key={`${row.ticker}-${i}`}>
                    <td className="mono">{row.ticker}</td>
                    <td>{row.final_score?.toFixed(2) ?? '--'}</td>
                    <td style={{ color: decisionColor(row.decision), fontWeight: 600 }}>
                      {row.decision || '--'}
                    </td>
                    <td>
                      {row.confidence != null ? `${(row.confidence * 100).toFixed(0)}%` : '--'}
                    </td>
                    <td>{row.trend || '--'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

export default WatchlistScanner;
