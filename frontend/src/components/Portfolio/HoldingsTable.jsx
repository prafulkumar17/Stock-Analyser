import { useMemo, useState } from 'react';
import { inr, inrSigned, num, pct, pnlClass } from './format';

const ASSET_CLASSES = [
  { key: 'all', label: 'All' },
  { key: 'equity', label: 'Equity' },
  { key: 'option', label: 'Options' },
  { key: 'mf', label: 'MF' },
  { key: 'commodity', label: 'Commodity' },
];

const SORT_COLS = {
  instrument: (h) => h.instrument,
  pnl_inr: (h) => h.pnl_inr,
  pnl_pct: (h) => h.pnl_pct,
  invested: (h) => h.invested_inr,
  current_value: (h) => h.current_value_inr,
  days_open: (h) => h.days_open,
};

export default function HoldingsTable({ holdings }) {
  const [filter, setFilter] = useState('all');
  const [sortBy, setSortBy] = useState('pnl_inr');
  const [sortDir, setSortDir] = useState('asc'); // worst-first by default — what you want to look at

  const counts = useMemo(() => {
    const c = { all: holdings.length, equity: 0, option: 0, mf: 0, commodity: 0 };
    for (const h of holdings) c[h.asset_class] = (c[h.asset_class] || 0) + 1;
    return c;
  }, [holdings]);

  const visible = useMemo(() => {
    const filtered = filter === 'all' ? holdings : holdings.filter((h) => h.asset_class === filter);
    const getter = SORT_COLS[sortBy] || SORT_COLS.pnl_inr;
    const sorted = [...filtered].sort((a, b) => {
      const av = getter(a);
      const bv = getter(b);
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av);
      }
      const an = Number.isFinite(av) ? av : 0;
      const bn = Number.isFinite(bv) ? bv : 0;
      return sortDir === 'asc' ? an - bn : bn - an;
    });
    return sorted;
  }, [holdings, filter, sortBy, sortDir]);

  const toggleSort = (col) => {
    if (sortBy === col) setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    else { setSortBy(col); setSortDir('desc'); }
  };

  const arrow = (col) => {
    if (sortBy !== col) return null;
    return <span className="sort-arrow">{sortDir === 'asc' ? '▲' : '▼'}</span>;
  };

  if (!holdings.length) {
    return <div className="pf-empty">No open positions.</div>;
  }

  return (
    <>
      <div className="pf-pills" style={{ marginBottom: '12px' }}>
        {ASSET_CLASSES.map(({ key, label }) => (
          <button
            key={key}
            type="button"
            className={`pf-pill ${filter === key ? 'active' : ''}`}
            onClick={() => setFilter(key)}
          >
            {label} <span className="count">{counts[key] || 0}</span>
          </button>
        ))}
      </div>

      <div className="pf-table-wrap"><table className="pf-grid">
        <thead>
          <tr>
            <th onClick={() => toggleSort('instrument')}>Instrument{arrow('instrument')}</th>
            <th>Asset</th>
            <th>Dir</th>
            <th className="r">Qty</th>
            <th className="r">Avg</th>
            <th className="r">LTP</th>
            <th className="r">Stop</th>
            <th className="r">Target</th>
            <th className="r" onClick={() => toggleSort('invested')}>Invested{arrow('invested')}</th>
            <th className="r" onClick={() => toggleSort('current_value')}>Cur. val{arrow('current_value')}</th>
            <th className="r" onClick={() => toggleSort('pnl_inr')}>P&amp;L ₹{arrow('pnl_inr')}</th>
            <th className="r" onClick={() => toggleSort('pnl_pct')}>P&amp;L %{arrow('pnl_pct')}</th>
            <th className="r" onClick={() => toggleSort('days_open')}>Days{arrow('days_open')}</th>
          </tr>
        </thead>
        <tbody>
          {visible.map((h) => (
            <tr key={`${h.asset_class}-${h.trade_id}`}>
              <td className="pf-instrument">
                <div className="tk">{h.instrument}</div>
                {h.instrument_sub && <div className="sub2">{h.instrument_sub}</div>}
              </td>
              <td>
                <span className={`pf-asset-pill asset-${h.asset_class}`}>
                  {h.asset_class}
                </span>
              </td>
              <td>
                {h.direction
                  ? <span className={`pf-dir-${h.direction}`}>{h.direction}</span>
                  : <span style={{ color: 'var(--text-secondary)' }}>—</span>}
              </td>
              <td className="r">{num(h.quantity, h.quantity < 1 ? 4 : 2)}</td>
              <td className="r">{num(h.entry_price)}</td>
              <td className="r"><strong>{num(h.current_price)}</strong></td>
              <td className="r pf-stop">{num(h.stop_loss)}</td>
              <td className="r pf-target">{num(h.target_price)}</td>
              <td className="r">{inr(h.invested_inr)}</td>
              <td className="r">{inr(h.current_value_inr)}</td>
              <td className={`r ${pnlClass(h.pnl_inr)}`}>{inrSigned(h.pnl_inr)}</td>
              <td className={`r ${pnlClass(h.pnl_pct)}`}>{pct(h.pnl_pct)}</td>
              <td className="r">{h.days_open}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </>
  );
}
