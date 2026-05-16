import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from 'recharts';
import { inr, inrCompact, inrSigned, pct, pnlClass, dateOnly } from './format';

function CurveTooltip({ active, payload }) {
  if (!active || !payload || !payload.length) return null;
  const p = payload[0].payload;
  return (
    <div style={{
      background: '#0b0f19',
      border: '1px solid rgba(255,255,255,0.08)',
      borderRadius: 8,
      padding: '8px 12px',
      fontFamily: 'ui-monospace, "SF Mono", Menlo, monospace',
      fontSize: 12,
      color: '#f8fafc',
    }}>
      <div style={{ color: '#94a3b8', marginBottom: 4 }}>{p.date}</div>
      <div><strong>{inr(p.portfolio_equity)}</strong></div>
      <div className={pnlClass(p.pct_return_today)}>{pct(p.pct_return_today)} today</div>
      <div className={pnlClass(p.cumulative_return)} style={{ fontSize: 11 }}>
        {pct(p.cumulative_return)} cumulative
      </div>
    </div>
  );
}

export default function PerformanceChart({ payload }) {
  if (!payload || !payload.rows.length) {
    return <div className="pf-empty">No equity-curve data yet.</div>;
  }

  const data = payload.rows.map((r) => ({
    ...r,
    date: typeof r.date === 'string' ? r.date.slice(0, 10) : dateOnly(r.date),
  }));

  const equities = data.map((d) => d.portfolio_equity);
  const peak = Math.max(...equities);
  const current = equities[equities.length - 1];
  const drawdown = payload.rows[payload.rows.length - 1].drawdown_from_peak;

  // Pad y-axis a bit so the line isn't flush against the top/bottom
  const minEq = Math.min(...equities);
  const maxEq = Math.max(...equities);
  const span = Math.max(maxEq - minEq, maxEq * 0.001);
  const yMin = minEq - span * 0.2;
  const yMax = maxEq + span * 0.2;

  return (
    <>
      <div className="pf-chart-wrap">
        <div className="pf-chart-title">
          <h3>Portfolio equity · last {data.length} day{data.length === 1 ? '' : 's'}</h3>
          <span className="summary-pill">
            peak {inrCompact(peak)} · current {inrCompact(current)} ·{' '}
            <span className={pnlClass(drawdown)}>{pct(drawdown)} drawdown</span>
          </span>
        </div>
        <div style={{ width: '100%', height: 280 }}>
          <ResponsiveContainer>
            <LineChart data={data} margin={{ top: 10, right: 24, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#1e293b" strokeDasharray="3 4" vertical={false} />
              <XAxis
                dataKey="date"
                stroke="#64748b"
                style={{ fontSize: 11, fontFamily: 'ui-monospace' }}
                tickMargin={8}
              />
              <YAxis
                stroke="#64748b"
                style={{ fontSize: 11, fontFamily: 'ui-monospace' }}
                domain={[yMin, yMax]}
                tickFormatter={inrCompact}
                width={80}
              />
              <Tooltip content={<CurveTooltip />} />
              <ReferenceLine y={peak} stroke="#475569" strokeDasharray="4 4" label={{ value: 'peak', fill: '#64748b', fontSize: 10, position: 'right' }} />
              <Line
                type="monotone"
                dataKey="portfolio_equity"
                stroke="#3b82f6"
                strokeWidth={2.5}
                dot={{ r: 3, fill: '#3b82f6' }}
                activeDot={{ r: 5 }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="pf-table-wrap"><table className="pf-grid">
        <thead>
          <tr>
            <th>Date</th>
            <th className="r">Realized today</th>
            <th className="r">Unrealized total</th>
            <th className="r">Cash</th>
            <th className="r">Open MTM</th>
            <th className="r">Equity</th>
            <th className="r">% today</th>
            <th className="r">Cumulative</th>
            <th className="r">Drawdown</th>
          </tr>
        </thead>
        <tbody>
          {data.map((r) => (
            <tr key={r.date}>
              <td>{r.date}</td>
              <td className={`r ${pnlClass(r.realized_pnl_today)}`}>{inrSigned(r.realized_pnl_today)}</td>
              <td className={`r ${pnlClass(r.unrealized_pnl_total)}`}>{inrSigned(r.unrealized_pnl_total)}</td>
              <td className="r">{inr(r.cash_inr)}</td>
              <td className="r">{inr(r.open_positions_mtm)}</td>
              <td className="r"><strong>{inr(r.portfolio_equity)}</strong></td>
              <td className={`r ${pnlClass(r.pct_return_today)}`}>{pct(r.pct_return_today)}</td>
              <td className={`r ${pnlClass(r.cumulative_return)}`}>{pct(r.cumulative_return)}</td>
              <td className={`r ${pnlClass(r.drawdown_from_peak)}`}>{pct(r.drawdown_from_peak)}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </>
  );
}
