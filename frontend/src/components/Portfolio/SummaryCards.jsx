import { inr, inrSigned, pct, pnlClass } from './format';

function Card({ label, value, sub, valueClass = '' }) {
  return (
    <div className="pf-card">
      <div className="lbl">{label}</div>
      <div className={`val ${valueClass}`}>{value}</div>
      {sub != null && <div className="sub">{sub}</div>}
    </div>
  );
}

export default function SummaryCards({ summary }) {
  if (!summary) return null;
  const overallCls = pnlClass(summary.overall_pnl_inr);
  const todayCls = pnlClass(summary.today_pnl_inr);
  const drawdownCls = pnlClass(summary.drawdown_from_peak);
  const cumCls = pnlClass(summary.cumulative_return);

  return (
    <div className="pf-cards">
      <Card
        label="Invested"
        value={inr(summary.invested_inr)}
        sub={`${summary.n_open} open positions`}
      />
      <Card
        label="Current value"
        value={inr(summary.current_value_inr)}
        sub={`cash ${inr(summary.cash_inr)}`}
      />
      <Card
        label="Overall P&L"
        value={inrSigned(summary.overall_pnl_inr)}
        valueClass={overallCls}
        sub={<span className={overallCls}>{pct(summary.overall_pnl_pct)}</span>}
      />
      <Card
        label="Today's P&L"
        value={inrSigned(summary.today_pnl_inr)}
        valueClass={todayCls}
        sub={<span className={todayCls}>{pct(summary.today_pnl_pct)}</span>}
      />
      <Card
        label="Portfolio equity"
        value={inr(summary.portfolio_equity_inr)}
        sub={<span className={cumCls}>{pct(summary.cumulative_return)} lifetime</span>}
      />
      <Card
        label="Drawdown"
        value={pct(summary.drawdown_from_peak)}
        valueClass={drawdownCls}
        sub="from peak"
      />
    </div>
  );
}
