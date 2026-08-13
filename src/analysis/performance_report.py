"""
Ledger performance & attribution report.

Turns the PaperTrade ledger into a scorecard: win-rate, expectancy, profit
factor, max drawdown, and total return — computed overall AND broken down by
signal source (generated_by), asset class, conflict bucket, conviction band,
sector, and exit reason. Optionally benchmarks the strategy's realised return
against NIFTY buy-and-hold over the same window.

The metric math (`compute_metrics`) is a pure function over any objects that
expose `realized_pnl_inr`, `notional_inr`, and `closed_at`, so it is trivially
testable without a database. `build_report` wires it to the live ledger.

Run it:  python -m src.analysis.performance_report
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session


logger = logging.getLogger(__name__)

# Every terminal status the ledger writes. A trade counts toward performance
# only once it is closed — open trades have no realised P&L.
CLOSED_STATUSES = (
    "closed_target",
    "closed_stop",
    "closed_time",
    "closed_theta",
    "closed_eod",
    "closed_trail",
    "closed_reverse",
    "closed_thesis_exit",
)


@dataclass
class Metrics:
    """Aggregate performance over a set of closed trades. Currency = INR."""
    n: int = 0
    wins: int = 0
    losses: int = 0
    breakeven: int = 0
    win_rate: float = 0.0            # wins / n
    gross_profit: float = 0.0        # sum of positive P&L
    gross_loss: float = 0.0          # sum of |negative P&L| (positive number)
    total_pnl: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0            # positive number
    expectancy: float = 0.0          # average P&L per trade (the edge, in INR)
    profit_factor: float = 0.0       # gross_profit / gross_loss (inf if no losses)
    total_notional: float = 0.0
    total_return_pct: float = 0.0    # total_pnl / total_notional * 100
    max_drawdown: float = 0.0        # worst peak-to-trough on the realised-P&L curve (INR)
    best: float = 0.0
    worst: float = 0.0


def _pnl(trade) -> float:
    return trade.realized_pnl_inr or 0.0


def compute_metrics(trades: Iterable) -> Metrics:
    """
    Compute aggregate metrics over an iterable of CLOSED trades.

    Each trade must expose `realized_pnl_inr` (float|None), `notional_inr`
    (float|None), and `closed_at` (datetime|None, used only for drawdown
    ordering). Pure — no DB, no network. Empty input returns a zeroed Metrics.
    """
    trades = list(trades)
    m = Metrics()
    m.n = len(trades)
    if m.n == 0:
        return m

    pnls = [_pnl(t) for t in trades]
    m.wins = sum(1 for p in pnls if p > 0)
    m.losses = sum(1 for p in pnls if p < 0)
    m.breakeven = m.n - m.wins - m.losses
    m.win_rate = m.wins / m.n
    m.gross_profit = sum(p for p in pnls if p > 0)
    m.gross_loss = -sum(p for p in pnls if p < 0)  # make positive
    m.total_pnl = sum(pnls)
    m.avg_win = m.gross_profit / m.wins if m.wins else 0.0
    m.avg_loss = m.gross_loss / m.losses if m.losses else 0.0
    m.expectancy = m.total_pnl / m.n
    if m.gross_loss > 0:
        m.profit_factor = m.gross_profit / m.gross_loss
    else:
        m.profit_factor = float("inf") if m.gross_profit > 0 else 0.0
    m.total_notional = sum((t.notional_inr or 0.0) for t in trades)
    m.total_return_pct = (
        m.total_pnl / m.total_notional * 100 if m.total_notional else 0.0
    )
    m.best = max(pnls)
    m.worst = min(pnls)

    # Max drawdown on the cumulative realised-P&L curve, ordered by close time.
    ordered = sorted(trades, key=lambda t: t.closed_at or datetime.min)
    cum = 0.0
    peak = 0.0
    mdd = 0.0
    for t in ordered:
        cum += _pnl(t)
        if cum > peak:
            peak = cum
        drawdown = peak - cum
        if drawdown > mdd:
            mdd = drawdown
    m.max_drawdown = mdd
    return m


def attribute(trades: Iterable, key_fn: Callable) -> dict:
    """
    Group trades by `key_fn(trade)` and compute Metrics per group.

    Returns an insertion-ordered dict sorted by group key (as string), so the
    rendered report is stable. This is where the edge hides — a slice with
    positive expectancy is a signal source worth keeping; a negative one is a
    leak worth cutting.
    """
    groups: dict = {}
    for t in trades:
        groups.setdefault(key_fn(t), []).append(t)
    return {
        k: compute_metrics(v)
        for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))
    }


def conviction_band(conviction: Optional[float]) -> str:
    """Bucket a BrainCall conviction score into report bands."""
    if conviction is None:
        return "unknown"
    if conviction < 0.75:
        return "<0.75"
    if conviction < 0.85:
        return "0.75-0.85"
    return ">=0.85"


def risk_multiple_summary(trades) -> Optional[dict]:
    """
    Express outcomes in R (multiples of rupees risked at entry = |entry-stop|*qty).

    Expectancy-in-R is the cleanest edge metric. MFE/MAE-in-R reveal whether
    exits are calibrated: winners with deep adverse excursion mean stops nearly
    stopped them out (too tight); losers with high favorable excursion mean the
    target was too far and gains were given back. Trades with no stop or no
    recorded excursion are skipped.
    """
    realized, mfes, maes = [], [], []
    winners_mae, losers_mfe = [], []
    for t in trades:
        entry, stop, qty = t.entry_price, t.stop_loss, t.quantity
        if entry is None or stop is None or qty is None:
            continue
        risk = abs(entry - stop) * qty
        if risk <= 0:
            continue
        r = (t.realized_pnl_inr or 0.0) / risk
        realized.append(r)
        won = (t.realized_pnl_inr or 0.0) > 0
        if t.mfe_inr is not None:
            mfes.append(t.mfe_inr / risk)
            if not won:
                losers_mfe.append(t.mfe_inr / risk)
        if t.mae_inr is not None:
            maes.append(t.mae_inr / risk)
            if won:
                winners_mae.append(t.mae_inr / risk)
    if not realized:
        return None

    def _avg(xs):
        return sum(xs) / len(xs) if xs else None

    return {
        "n": len(realized),
        "expectancy_R": _avg(realized),
        "avg_mfe_R": _avg(mfes),
        "avg_mae_R": _avg(maes),
        "winners_avg_mae_R": _avg(winners_mae),
        "losers_avg_mfe_R": _avg(losers_mfe),
    }


def _nifty_closes_by_date(start: datetime, end: datetime) -> dict:
    """{date -> NIFTY close} over [start, end]. Best-effort via yfinance."""
    try:
        import yfinance as yf

        data = yf.download("^NSEI", start=start.date().isoformat(),
                           end=end.date().isoformat(), progress=False)
        if data is None or data.empty:
            return {}
        return {idx.date(): float(c)
                for idx, c in zip(data.index, data["Close"].tolist())}
    except Exception as e:  # pragma: no cover - network/dep dependent
        logger.warning("[performance_report] NIFTY history fetch failed: %s", e)
        return {}


def _nifty_on_or_before(nifty_by_date: dict, d) -> Optional[float]:
    if d in nifty_by_date:
        return nifty_by_date[d]
    earlier = [dt for dt in nifty_by_date if dt <= d]
    return nifty_by_date[max(earlier)] if earlier else None


def per_trade_alpha_summary(trades, nifty_by_date: dict) -> Optional[dict]:
    """
    Per-trade alpha = the trade's % return minus NIFTY's % move over the exact
    same holding window. Separates skill from riding (or fighting) the market.
    Uses daily NIFTY closes (date granularity) — fine for multi-day swing trades.
    """
    if not nifty_by_date:
        return None
    alphas = []
    beat = 0
    for t in trades:
        if t.opened_at is None or t.closed_at is None:
            continue
        n0 = _nifty_on_or_before(nifty_by_date, t.opened_at.date())
        n1 = _nifty_on_or_before(nifty_by_date, t.closed_at.date())
        if not n0 or not n1 or n0 <= 0:
            continue
        nifty_ret = (n1 - n0) / n0 * 100
        trade_ret = (t.realized_pnl_pct or 0.0) * 100  # realized_pnl_pct is a fraction
        a = trade_ret - nifty_ret
        alphas.append(a)
        if a > 0:
            beat += 1
    if not alphas:
        return None
    return {
        "n": len(alphas),
        "avg_alpha_pct": sum(alphas) / len(alphas),
        "pct_beating_nifty": beat / len(alphas) * 100,
    }


@dataclass
class Report:
    generated_at: datetime
    window_start: Optional[datetime]
    window_end: Optional[datetime]
    overall: Metrics
    by: dict = field(default_factory=dict)  # dimension name -> {group: Metrics}
    benchmark_label: Optional[str] = None
    benchmark_return_pct: Optional[float] = None  # buy-and-hold benchmark over the window
    alpha_pct: Optional[float] = None             # strategy return - benchmark return
    risk_multiples: Optional[dict] = None         # R-multiple summary (see risk_multiple_summary)
    per_trade_alpha: Optional[dict] = None        # avg per-trade alpha vs NIFTY over each hold
    shadow: Optional[dict] = None                 # filtered-out signals' hypothetical outcomes


def _nifty_buyhold_return_pct(start: datetime, end: datetime) -> Optional[float]:
    """
    Default benchmark: NIFTY 50 buy-and-hold % return over [start, end].

    Best-effort via yfinance (^NSEI). Returns None on any failure so the report
    still renders without a benchmark. Kept out of the pure metric path so tests
    inject a deterministic function instead.
    """
    try:
        import yfinance as yf

        data = yf.download(
            "^NSEI",
            start=start.date().isoformat(),
            end=(end.date()).isoformat() or None,
            progress=False,
        )
        if data is None or data.empty:
            return None
        closes = data["Close"].dropna()
        if len(closes) < 2:
            return None
        first = float(closes.iloc[0])
        last = float(closes.iloc[-1])
        if first <= 0:
            return None
        return (last - first) / first * 100
    except Exception as e:  # pragma: no cover - network/dep dependent
        logger.warning("[performance_report] NIFTY benchmark failed: %s", e)
        return None


def build_report(
    db: Session,
    benchmark_fn: Optional[Callable[[datetime, datetime], Optional[float]]] = _nifty_buyhold_return_pct,
    nifty_history_fn: Optional[Callable[[datetime, datetime], dict]] = _nifty_closes_by_date,
) -> Report:
    """
    Load all closed PaperTrades and build the full attribution report.

    `benchmark_fn(start, end) -> pct | None` is injectable (default: NIFTY
    buy-and-hold). Pass a stub in tests, or None to skip benchmarking.
    """
    from src.data.database import BrainCall, PaperTrade

    trades = (
        db.query(PaperTrade)
        .filter(PaperTrade.status.in_(CLOSED_STATUSES))
        .all()
    )

    overall = compute_metrics(trades)

    # conviction lives on the originating BrainCall — join by call_id
    call_ids = [t.call_id for t in trades if t.call_id]
    conviction_by_call: dict = {}
    if call_ids:
        rows = (
            db.query(BrainCall.call_id, BrainCall.conviction)
            .filter(BrainCall.call_id.in_(call_ids))
            .all()
        )
        conviction_by_call = {cid: conv for cid, conv in rows}

    def _conv_band(t) -> str:
        return conviction_band(conviction_by_call.get(t.call_id))

    by = {
        "signal source (generated_by)": attribute(
            trades, lambda t: t.generated_by or "unknown"
        ),
        "asset class": attribute(trades, lambda t: t.asset_class or "unknown"),
        "conflict bucket": attribute(
            trades, lambda t: t.conflict_bucket or "unknown"
        ),
        "conviction band": attribute(trades, _conv_band),
        "sector": attribute(trades, lambda t: t.sector or "unknown"),
        "exit reason": attribute(trades, lambda t: t.exit_reason or t.status or "unknown"),
    }

    opened = [t.opened_at for t in trades if t.opened_at]
    closed = [t.closed_at for t in trades if t.closed_at]
    window_start = min(opened) if opened else None
    window_end = max(closed) if closed else None

    benchmark_label = None
    benchmark_return_pct = None
    alpha_pct = None
    if benchmark_fn is not None and window_start and window_end:
        benchmark_return_pct = benchmark_fn(window_start, window_end)
        if benchmark_return_pct is not None:
            benchmark_label = "NIFTY 50 buy & hold"
            alpha_pct = overall.total_return_pct - benchmark_return_pct

    per_trade_alpha = None
    if nifty_history_fn is not None and window_start and window_end:
        per_trade_alpha = per_trade_alpha_summary(
            trades, nifty_history_fn(window_start, window_end)
        )

    return Report(
        generated_at=datetime.utcnow(),
        window_start=window_start,
        window_end=window_end,
        overall=overall,
        by=by,
        benchmark_label=benchmark_label,
        benchmark_return_pct=benchmark_return_pct,
        alpha_pct=alpha_pct,
        risk_multiples=risk_multiple_summary(trades),
        per_trade_alpha=per_trade_alpha,
        shadow=_shadow_summary_safe(db),
    )


def _shadow_summary_safe(db: Session) -> Optional[dict]:
    try:
        from src.analysis.shadow_signals import shadow_summary
        return shadow_summary(db)
    except Exception as e:  # pragma: no cover
        logger.warning("[performance_report] shadow summary failed: %s", e)
        return None


def _fmt_inr(x: float) -> str:
    return f"Rs {x:,.0f}"


def _metrics_line(label: str, m: Metrics) -> str:
    pf = "inf" if m.profit_factor == float("inf") else f"{m.profit_factor:.2f}"
    return (
        f"  {label:<24} n={m.n:<4} win={m.win_rate*100:5.1f}%  "
        f"exp={_fmt_inr(m.expectancy):>12}/trade  PF={pf:>5}  "
        f"P&L={_fmt_inr(m.total_pnl):>13}  ret={m.total_return_pct:6.1f}%"
    )


def render_text(report: Report) -> str:
    """Human-readable report for the console or an email body."""
    o = report.overall
    lines: list[str] = []
    lines.append("=" * 78)
    lines.append("LEDGER PERFORMANCE & ATTRIBUTION REPORT")
    lines.append(f"generated: {report.generated_at:%Y-%m-%d %H:%M} UTC")
    if report.window_start and report.window_end:
        lines.append(
            f"window:    {report.window_start:%Y-%m-%d} -> {report.window_end:%Y-%m-%d}"
        )
    lines.append("=" * 78)

    if o.n == 0:
        lines.append("")
        lines.append("No closed trades yet — nothing to measure. Let the ledger")
        lines.append("accumulate closed positions, then re-run.")
        lines.append("=" * 78)
        return "\n".join(lines)

    pf = "inf" if o.profit_factor == float("inf") else f"{o.profit_factor:.2f}"
    lines.append("")
    lines.append("OVERALL")
    lines.append(f"  trades closed .......... {o.n}   ({o.wins}W / {o.losses}L / {o.breakeven}BE)")
    lines.append(f"  win rate ............... {o.win_rate*100:.1f}%")
    lines.append(f"  expectancy / trade ..... {_fmt_inr(o.expectancy)}   <- the edge; must be > 0")
    lines.append(f"  profit factor .......... {pf}   (gross win / gross loss; > 1 = profitable)")
    lines.append(f"  total P&L .............. {_fmt_inr(o.total_pnl)}")
    lines.append(f"  total return ........... {o.total_return_pct:.1f}%  on {_fmt_inr(o.total_notional)} deployed")
    lines.append(f"  avg win / avg loss ..... {_fmt_inr(o.avg_win)} / {_fmt_inr(o.avg_loss)}")
    lines.append(f"  best / worst trade ..... {_fmt_inr(o.best)} / {_fmt_inr(o.worst)}")
    lines.append(f"  max drawdown ........... {_fmt_inr(o.max_drawdown)}")

    if report.benchmark_label:
        lines.append("")
        lines.append("BENCHMARK")
        lines.append(f"  {report.benchmark_label} ... {report.benchmark_return_pct:.1f}%")
        verdict = "BEATING" if (report.alpha_pct or 0) > 0 else "TRAILING"
        lines.append(f"  strategy alpha ......... {report.alpha_pct:+.1f}%   ({verdict} the index)")

    rm = report.risk_multiples
    if rm:
        def _r(x):
            return f"{x:+.2f}R" if x is not None else "  n/a"
        lines.append("")
        lines.append("RISK MULTIPLES  (R = rupees risked at entry = |entry-stop| x qty)")
        lines.append(f"  expectancy ............. {_r(rm['expectancy_R'])} / trade   <- edge in R; must be > 0")
        lines.append(f"  avg favorable run ...... {_r(rm['avg_mfe_R'])}")
        lines.append(f"  avg adverse run ........ {_r(rm['avg_mae_R'])}")
        lines.append(f"  winners' worst dip ..... {_r(rm['winners_avg_mae_R'])}   (deep = stops nearly stopped out winners)")
        lines.append(f"  losers' best run ....... {_r(rm['losers_avg_mfe_R'])}   (high = targets too far; gains given back)")

    pa = report.per_trade_alpha
    if pa:
        lines.append("")
        lines.append("PER-TRADE ALPHA  (each trade's return minus NIFTY over its own hold)")
        lines.append(f"  avg alpha / trade ...... {pa['avg_alpha_pct']:+.2f}%   <- skill vs riding the market")
        lines.append(f"  trades beating NIFTY ... {pa['pct_beating_nifty']:.0f}%  (of {pa['n']})")

    sh = report.shadow
    if sh:
        lines.append("")
        lines.append("FILTERED-OUT SIGNALS  (what your filters skipped — hypothetical outcomes)")
        lines.append(f"  skipped & resolved ..... {sh['n']}")
        lines.append(f"  would-be win rate ...... {sh['win_rate']:.1f}%")
        lines.append(f"  would-be avg return .... {sh['avg_return_pct']:+.2f}%")
        for reason, g in sh["by_reason"].items():
            lines.append(
                f"    by {reason:<8} n={g['n']:<4} win={g['win_rate']:5.1f}%  "
                f"avg={g['avg_return_pct']:+.2f}%"
            )
        lines.append("  (if these beat your taken trades, a filter may be too aggressive)")

    for dim, groups in report.by.items():
        lines.append("")
        lines.append(f"BY {dim.upper()}")
        for key, m in groups.items():
            lines.append(_metrics_line(str(key), m))

    lines.append("")
    lines.append("=" * 78)
    return "\n".join(lines)


def render_html(report: Report) -> str:
    """Gmail-friendly HTML: the monospace text report in a <pre> block."""
    import html as _html

    body = _html.escape(render_text(report))
    return (
        '<div style="font-family:monospace;white-space:pre;'
        'font-size:12px;line-height:1.4;">'
        f"{body}</div>"
    )


def main() -> None:  # pragma: no cover - thin CLI wrapper
    from src.data.database import SessionLocal

    db = SessionLocal()
    try:
        report = build_report(db)
        print(render_text(report))
    finally:
        db.close()


if __name__ == "__main__":  # pragma: no cover
    main()
