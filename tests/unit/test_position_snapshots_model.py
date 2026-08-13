"""
The phase-2 recording table.

Indicator- and news-driven exits cannot be backtested today: the tables that
would carry that history are empty (position_analysis_results 0 rows,
stock_analyses 0, news_articles 0; scan_results holds 90 rows of one-off scans,
not a per-position time series). This table starts accumulating it.

Deliberately NOT position_analysis_results — that table is LLM-shaped (action,
reasoning, updated_conviction) and packing indicator blobs into changes_json
would be a hack.
"""
from datetime import date, datetime

from src.data.database import PositionSnapshot


def test_snapshot_round_trips(in_memory_db):
    s = PositionSnapshot(
        trade_id="t1", ticker="TEST.NS", snapshot_date=date(2026, 8, 13),
        captured_at=datetime(2026, 8, 13, 10, 5),
        rsi=61.2, macd_histogram=1.4, sma_50_distance_pct=3.2,
        atr_pct=1.8, volume_trend="Increasing",
        news_count_24h=2, news_sentiment=0.4,
        unrealized_pnl_inr=250.0, mfe_inr=300.0, mae_inr=-40.0, days_open=2,
    )
    in_memory_db.add(s); in_memory_db.commit()

    got = in_memory_db.query(PositionSnapshot).one()
    assert got.ticker == "TEST.NS"
    assert got.rsi == 61.2
    assert got.days_open == 2


def test_indicator_fields_are_optional(in_memory_db):
    """A ticker yfinance cannot price must still record position state."""
    s = PositionSnapshot(
        trade_id="t2", ticker="ILLIQUID.NS", snapshot_date=date(2026, 8, 13),
        captured_at=datetime(2026, 8, 13, 10, 5),
        unrealized_pnl_inr=-10.0, mfe_inr=0.0, mae_inr=-10.0, days_open=1,
    )
    in_memory_db.add(s); in_memory_db.commit()

    got = in_memory_db.query(PositionSnapshot).filter_by(trade_id="t2").one()
    assert got.rsi is None
    assert got.volume_trend is None
