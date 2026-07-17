"""Tests for the ledger performance & attribution report."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from src.data.database import BrainCall, PaperTrade
from src.analysis.performance_report import (
    Metrics,
    attribute,
    build_report,
    compute_metrics,
    conviction_band,
    per_trade_alpha_summary,
    render_text,
)


def test_per_trade_alpha_summary():
    # trade held 5/1 -> 5/3, NIFTY 100 -> 102 (+2%); trade returned +5% -> alpha +3%.
    t = SimpleNamespace(opened_at=datetime(2026, 5, 1),
                        closed_at=datetime(2026, 5, 3), realized_pnl_pct=0.05)
    nifty = {date(2026, 5, 1): 100.0, date(2026, 5, 3): 102.0}
    s = per_trade_alpha_summary([t], nifty)
    assert s["n"] == 1
    assert abs(s["avg_alpha_pct"] - 3.0) < 1e-6
    assert s["pct_beating_nifty"] == 100.0


def _t(pnl, notional=1000.0, closed_at=None, **extra):
    """Lightweight stand-in trade for the pure-metric tests."""
    return SimpleNamespace(
        realized_pnl_inr=pnl,
        notional_inr=notional,
        closed_at=closed_at or datetime(2026, 1, 1),
        **extra,
    )


def test_compute_metrics_empty_is_zeroed():
    m = compute_metrics([])
    assert m.n == 0
    assert m.win_rate == 0.0
    assert m.expectancy == 0.0
    assert m.profit_factor == 0.0


def test_compute_metrics_known_values():
    trades = [_t(100), _t(200), _t(-50), _t(300), _t(-150)]
    m = compute_metrics(trades)
    assert m.n == 5
    assert m.wins == 3 and m.losses == 2 and m.breakeven == 0
    assert m.win_rate == 0.6
    assert m.gross_profit == 600 and m.gross_loss == 200
    assert m.total_pnl == 400
    assert m.avg_win == 200 and m.avg_loss == 100
    assert m.expectancy == 80  # 400 / 5
    assert m.profit_factor == 3.0  # 600 / 200
    assert m.total_notional == 5000
    assert m.total_return_pct == 8.0  # 400 / 5000 * 100
    assert m.best == 300 and m.worst == -150


def test_profit_factor_infinite_when_no_losses():
    m = compute_metrics([_t(100), _t(50)])
    assert m.profit_factor == float("inf")
    assert m.losses == 0


def test_max_drawdown_peak_to_trough():
    # cumulative: 100, 70, 20, 220 ; peak stays 100 until the last ;
    # deepest trough is 100 - 20 = 80.
    trades = [
        _t(100, closed_at=datetime(2026, 1, 1)),
        _t(-30, closed_at=datetime(2026, 1, 2)),
        _t(-50, closed_at=datetime(2026, 1, 3)),
        _t(200, closed_at=datetime(2026, 1, 4)),
    ]
    m = compute_metrics(trades)
    assert m.max_drawdown == 80
    assert m.total_pnl == 220


def test_max_drawdown_orders_by_close_time_not_input_order():
    # Same trades shuffled — drawdown must use closed_at order, giving 80.
    trades = [
        _t(200, closed_at=datetime(2026, 1, 4)),
        _t(-50, closed_at=datetime(2026, 1, 3)),
        _t(100, closed_at=datetime(2026, 1, 1)),
        _t(-30, closed_at=datetime(2026, 1, 2)),
    ]
    assert compute_metrics(trades).max_drawdown == 80


def test_attribute_groups_and_scores_each():
    trades = [
        _t(100, generated_by="news_event"),
        _t(-40, generated_by="news_event"),
        _t(300, generated_by="proactive"),
    ]
    by = attribute(trades, lambda t: t.generated_by)
    assert set(by.keys()) == {"news_event", "proactive"}
    assert by["news_event"].n == 2 and by["news_event"].total_pnl == 60
    assert by["proactive"].n == 1 and by["proactive"].total_pnl == 300


def test_conviction_band_boundaries():
    assert conviction_band(None) == "unknown"
    assert conviction_band(0.74) == "<0.75"
    assert conviction_band(0.75) == "0.75-0.85"
    assert conviction_band(0.849) == "0.75-0.85"
    assert conviction_band(0.85) == ">=0.85"
    assert conviction_band(0.99) == ">=0.85"


# ---- DB-backed build_report --------------------------------------------------

def _seed_call(db, call_id, conviction):
    # article_id is part of a UNIQUE(article_id, ticker, direction, hour_bucket)
    # key, so derive a distinct one per call to avoid collisions in tests.
    db.add(BrainCall(
        call_id=call_id, article_id=f"art-{call_id}", ticker="RELIANCE.NS",
        direction="BUY", tier_depth=1, tier_conflict="Confirmed",
        conviction=conviction, hour_bucket=9,
    ))
    db.commit()


def _seed_closed_trade(db, trade_id, call_id, pnl, notional, status="closed_target",
                       generated_by="news_event", asset_class="equity",
                       conflict_bucket="Confirmed", sector="Energy"):
    db.add(PaperTrade(
        trade_id=trade_id, call_id=call_id, ticker="RELIANCE.NS", direction="BUY",
        status=status, generated_by=generated_by, asset_class=asset_class,
        conflict_bucket=conflict_bucket, sector=sector,
        notional_inr=notional, realized_pnl_inr=pnl,
        opened_at=datetime(2026, 5, 1), closed_at=datetime(2026, 5, 3),
        exit_reason=status,
    ))
    db.commit()


def test_build_report_counts_closed_only(in_memory_db):
    db = in_memory_db
    _seed_call(db, "c1", 0.9)
    _seed_call(db, "c2", 0.8)
    _seed_call(db, "c3", 0.9)
    _seed_closed_trade(db, "t1", "c1", pnl=100, notional=1000)
    _seed_closed_trade(db, "t2", "c2", pnl=-40, notional=1000)
    # an OPEN trade must be excluded (distinct call_id — it is UNIQUE)
    db.add(PaperTrade(trade_id="t3", call_id="c3", ticker="X", direction="BUY",
                      status="open", notional_inr=1000, opened_at=datetime(2026, 5, 1)))
    db.commit()

    report = build_report(db, benchmark_fn=None, nifty_history_fn=None)
    assert report.overall.n == 2
    assert report.overall.total_pnl == 60
    assert report.overall.total_return_pct == 3.0  # 60 / 2000 * 100


def test_build_report_conviction_attribution(in_memory_db):
    db = in_memory_db
    _seed_call(db, "c1", 0.9)   # >=0.85 band
    _seed_call(db, "c2", 0.8)   # 0.75-0.85 band
    _seed_closed_trade(db, "t1", "c1", pnl=100, notional=1000)
    _seed_closed_trade(db, "t2", "c2", pnl=-40, notional=1000)

    report = build_report(db, benchmark_fn=None, nifty_history_fn=None)
    bands = report.by["conviction band"]
    assert bands[">=0.85"].n == 1 and bands[">=0.85"].total_pnl == 100
    assert bands["0.75-0.85"].n == 1 and bands["0.75-0.85"].total_pnl == -40


def test_build_report_benchmark_and_alpha_injected(in_memory_db):
    db = in_memory_db
    _seed_call(db, "c1", 0.9)
    _seed_closed_trade(db, "t1", "c1", pnl=60, notional=2000)  # +3.0% return

    report = build_report(db, benchmark_fn=lambda start, end: 5.0, nifty_history_fn=None)
    assert report.benchmark_return_pct == 5.0
    assert report.alpha_pct == -2.0  # 3.0 - 5.0, trailing the index
    # render smoke: no crash, contains the headline metrics
    text = render_text(report)
    assert "OVERALL" in text and "BENCHMARK" in text


def test_render_text_handles_no_trades(in_memory_db):
    report = build_report(in_memory_db, benchmark_fn=None, nifty_history_fn=None)
    text = render_text(report)
    assert "No closed trades yet" in text
