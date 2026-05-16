import { inrSigned, num, pct, pnlClass, dt } from './format';

function reasonClass(reason) {
  if (!reason) return '';
  const r = String(reason).toLowerCase();
  if (r.includes('target')) return 'target';
  if (r.includes('stop')) return 'stop';
  if (r.includes('reverse')) return 'reverse';
  return '';
}

function reasonLabel(reason) {
  if (!reason) return '—';
  const r = String(reason).toLowerCase();
  if (r.includes('target')) return 'target';
  if (r.includes('stop')) return 'stop';
  if (r.includes('reverse')) return 'reverse';
  return reason;
}

export default function ClosedTradesTable({ payload }) {
  if (!payload) return null;
  if (!payload.trades.length) {
    return <div className="pf-empty">No closed trades yet.</div>;
  }
  const winRate = (payload.wins + payload.losses) > 0
    ? payload.wins / (payload.wins + payload.losses)
    : 0;

  return (
    <>
      <div className="pf-stats">
        <div className="pf-stat">
          <div className="stat-lbl">Closed trades</div>
          <div className="stat-val">{payload.trades.length}</div>
        </div>
        <div className="pf-stat">
          <div className="stat-lbl">Total realized</div>
          <div className={`stat-val ${pnlClass(payload.total_realized_inr)}`}>
            {inrSigned(payload.total_realized_inr)}
          </div>
        </div>
        <div className="pf-stat">
          <div className="stat-lbl">Win rate</div>
          <div className="stat-val">{pct(winRate, 1)}</div>
        </div>
        <div className="pf-stat">
          <div className="stat-lbl">Wins / Losses</div>
          <div className="stat-val">
            <span className="pos">{payload.wins}</span> / <span className="neg">{payload.losses}</span>
          </div>
        </div>
      </div>

      <div className="pf-table-wrap"><table className="pf-grid">
        <thead>
          <tr>
            <th>Closed</th>
            <th>Instrument</th>
            <th>Asset</th>
            <th>Dir</th>
            <th className="r">Entry</th>
            <th className="r">Exit</th>
            <th>Reason</th>
            <th className="r">Held</th>
            <th className="r">Realized ₹</th>
            <th className="r">%</th>
          </tr>
        </thead>
        <tbody>
          {payload.trades.map((t, i) => (
            <tr key={`${t.instrument}-${t.closed_at || i}`}>
              <td>{dt(t.closed_at)}</td>
              <td><strong>{t.instrument}</strong></td>
              <td>
                <span className={`pf-asset-pill asset-${t.asset_class}`}>{t.asset_class}</span>
              </td>
              <td>
                {t.direction
                  ? <span className={`pf-dir-${t.direction}`}>{t.direction}</span>
                  : <span style={{ color: 'var(--text-secondary)' }}>—</span>}
              </td>
              <td className="r">{num(t.entry_price)}</td>
              <td className="r">{num(t.exit_price)}</td>
              <td>
                <span className={`pf-reason-pill ${reasonClass(t.exit_reason)}`}>
                  {reasonLabel(t.exit_reason)}
                </span>
              </td>
              <td className="r">{t.holding_days}d</td>
              <td className={`r ${pnlClass(t.realized_pnl_inr)}`}>
                {inrSigned(t.realized_pnl_inr)}
              </td>
              <td className={`r ${pnlClass(t.realized_pnl_pct)}`}>
                {pct(t.realized_pnl_pct)}
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </>
  );
}
