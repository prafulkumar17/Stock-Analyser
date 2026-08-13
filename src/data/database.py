"""
Database — SQLAlchemy models and session management.
Supports SQLite (default) and PostgreSQL (via DATABASE_URL env var).
"""
import os
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, DateTime, Date, Text,
    Boolean, UniqueConstraint, ForeignKey,
)
from sqlalchemy.orm import declarative_base, sessionmaker
from dotenv import load_dotenv

load_dotenv()

# Database configuration: use DATABASE_URL if set, otherwise default to SQLite
DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "test.db"
    )
    DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class ScanResult(Base):
    """Stores market scanner results."""
    __tablename__ = "scan_results"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    scan_date = Column(DateTime, default=datetime.utcnow)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_sentiment_score = Column(Float)
    final_opportunity_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)


class StockAnalysis(Base):
    """Stores individual stock analysis results."""
    __tablename__ = "stock_analyses"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    analysis_date = Column(DateTime, default=datetime.utcnow)
    company_name = Column(String)
    industry = Column(String)
    sector = Column(String)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_score = Column(Float)
    final_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)
    confidence = Column(Float)
    reasoning = Column(Text)
    entry_price = Column(String)
    stop_loss = Column(Float)
    target_price = Column(Float)
    report_json = Column(Text)  # Full report as JSON
    research_json = Column(Text)  # Post-decision research as JSON


class NewsArticle(Base):
    """Stores fetched news articles for reference / vector search."""
    __tablename__ = "news_articles"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True)
    title = Column(String)
    summary = Column(Text)
    source = Column(String)
    url = Column(String)
    publication_date = Column(String)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    sentiment = Column(String)


# --- Brain (Phase 1) tables ---


class ProcessedArticle(Base):
    """Articles the brain has already reasoned about (dedupe gate)."""
    __tablename__ = "processed_articles"

    article_id = Column(String, primary_key=True)
    source = Column(String, nullable=False)
    fetched_at = Column(DateTime, default=datetime.utcnow)


class ActiveThesis(Base):
    """Open theses tracked for the reverse-trigger and cooldown logic."""
    __tablename__ = "active_theses"

    thesis_id = Column(String, primary_key=True)
    asset = Column(String, index=True, nullable=False)
    direction = Column(String, nullable=False)  # BUY / SELL
    opened_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    conviction = Column(Float, nullable=False)
    source_news_ids_json = Column(Text, default="[]")
    status = Column(String, default="open", index=True)
    closed_at = Column(DateTime, nullable=True)
    closed_by_call_id = Column(String, nullable=True)


class BrainCall(Base):
    """The brain's emitted recommendations."""
    __tablename__ = "brain_calls"

    call_id = Column(String, primary_key=True, default=lambda: __import__("uuid").uuid4().hex)
    article_id = Column(String, index=True, nullable=False)
    ticker = Column(String, index=True, nullable=False)
    direction = Column(String, nullable=False)
    entry_price = Column(String)
    entry_window = Column(String)
    stop_loss = Column(Float)
    target_price = Column(Float)
    time_horizon_days = Column(Integer)
    reasoning = Column(Text)
    tier_depth = Column(Integer, nullable=False)
    tier_conflict = Column(String, nullable=False)
    conviction = Column(Float, nullable=False)
    ripple_chain_json = Column(Text)
    source_news_json = Column(Text)
    per_asset_snapshot_json = Column(Text)
    thesis_id = Column(String, index=True)
    emit_market_state = Column(String)
    data_freshness = Column(String)
    sector = Column(String, index=True, nullable=True)
    generated_by = Column(String, default="news_event")
    timestamp = Column(DateTime, default=datetime.utcnow)
    hour_bucket = Column(Integer, nullable=False)

    # Phase 4a — asset class + MF metadata
    asset_class = Column(String, default="equity", index=True)
    mf_scheme_code = Column(String, nullable=True)
    mf_scheme_name = Column(String, nullable=True)
    mf_category = Column(String, nullable=True)
    sharpe_at_pick = Column(Float, nullable=True)
    nav_history_window_days = Column(Integer, nullable=True)

    # Phase 4b-i — option metadata
    option_underlying = Column(String, nullable=True, index=True)
    option_type = Column(String, nullable=True)
    option_strike = Column(Float, nullable=True)
    option_expiry = Column(Date, nullable=True, index=True)
    option_lot_size = Column(Integer, nullable=True)
    option_lots = Column(Integer, nullable=True)
    straddle_id = Column(String, nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint(
            "article_id", "ticker", "direction", "hour_bucket",
            name="uq_brain_call_dedupe",
        ),
    )


class BrainRunLog(Base):
    """Per-node audit trail for every brain run."""
    __tablename__ = "brain_run_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String, index=True, nullable=False)
    article_id = Column(String, index=True)
    node_name = Column(String, nullable=False)
    action = Column(String)
    reason = Column(Text)
    latency_ms = Column(Integer)
    llm_tokens = Column(Integer, default=0)
    timestamp = Column(DateTime, default=datetime.utcnow)


class LLMParseFailure(Base):
    __tablename__ = "llm_parse_failures"

    id = Column(Integer, primary_key=True, autoincrement=True)
    raw_response = Column(Text)
    prompt_hash = Column(String, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class ValidationFailure(Base):
    __tablename__ = "validation_failures"

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_hint = Column(String, index=True)
    reason = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)


class UniverseNomination(Base):
    """30-day cache for the nominate-and-validate path."""
    __tablename__ = "universe_nominations"

    ticker = Column(String, primary_key=True)
    valid = Column(Boolean, nullable=False)
    avg_volume_inr = Column(Float)
    validated_at = Column(DateTime, default=datetime.utcnow)


class PerAssetSnapshotCache(Base):
    """4-hour cache of the existing run_analysis() output per ticker."""
    __tablename__ = "per_asset_snapshots"

    ticker = Column(String, primary_key=True)
    snapshot_json = Column(Text, nullable=False)
    as_of = Column(DateTime, default=datetime.utcnow)


class ActiveSector(Base):
    """Sectors currently active for the proactive_scan job. Editable via REST."""
    __tablename__ = "active_sectors"

    sector = Column(String, primary_key=True)
    enabled = Column(Boolean, default=True)
    enabled_at = Column(DateTime, default=datetime.utcnow)


class SchedulerJobRun(Base):
    """Job-run history for the scheduler."""
    __tablename__ = "scheduler_job_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_name = Column(String, index=True)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String)              # 'success' | 'partial' | 'error'
    summary = Column(Text)
    error = Column(Text, nullable=True)


class PaperTrade(Base):
    """Pseudo-trade — one per emitted brain_call. Carries position lifecycle + P&L."""
    __tablename__ = "paper_trades"

    trade_id = Column(String, primary_key=True)
    call_id = Column(String, ForeignKey("brain_calls.call_id"),
                     unique=True, nullable=False, index=True)
    ticker = Column(String, index=True)
    direction = Column(String)                  # BUY / SELL / REVERSE
    sector = Column(String, index=True)
    tier = Column(Integer)                      # 1 / 2 / 3
    conflict_bucket = Column(String)            # Confirmed / News-only / Conflicted
    generated_by = Column(String)               # news_event / proactive

    # Sizing — fixed per design
    notional_inr = Column(Float)
    entry_price = Column(Float)
    quantity = Column(Float)
    stop_loss = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    time_horizon_days = Column(Integer)
    expires_at = Column(DateTime)

    # Lifecycle
    opened_at = Column(DateTime, default=datetime.utcnow)
    status = Column(String, default="open", index=True)
    closed_at = Column(DateTime, nullable=True)
    exit_price = Column(Float, nullable=True)
    exit_reason = Column(String, nullable=True)
    realized_pnl_inr = Column(Float, nullable=True)
    realized_pnl_pct = Column(Float, nullable=True)
    unrealized_pnl_inr = Column(Float, nullable=True)
    last_marked_at = Column(DateTime, nullable=True)
    current_price = Column(Float, nullable=True)
    # Excursion tracking (updated every mark) — best/worst unrealized P&L the
    # trade reached while open. Feeds R-multiple analysis: was the stop too
    # tight (deep MAE then recovery) / target too far (high MFE then reversal)?
    mfe_inr = Column(Float, nullable=True)   # max favorable excursion (INR)
    mae_inr = Column(Float, nullable=True)   # max adverse excursion (INR, <= 0)

    # Phase 4a — asset class + MF metadata
    asset_class = Column(String, default="equity", index=True)
    mf_scheme_code = Column(String, nullable=True)
    mf_scheme_name = Column(String, nullable=True)
    mf_category = Column(String, nullable=True)
    sharpe_at_pick = Column(Float, nullable=True)
    nav_history_window_days = Column(Integer, nullable=True)

    # Phase 4b-i — option metadata
    option_underlying = Column(String, nullable=True, index=True)
    option_type = Column(String, nullable=True)
    option_strike = Column(Float, nullable=True)
    option_expiry = Column(Date, nullable=True, index=True)
    option_lot_size = Column(Integer, nullable=True)
    option_lots = Column(Integer, nullable=True)
    straddle_id = Column(String, nullable=True, index=True)

    # Phase 4b-iv — option decision-support snapshot (Greeks/IV/OI/spot)
    # captured at entry (frozen) and on each MTM tick (current_*).
    entry_iv = Column(Float, nullable=True)
    entry_delta = Column(Float, nullable=True)
    entry_gamma = Column(Float, nullable=True)
    entry_theta = Column(Float, nullable=True)
    entry_vega = Column(Float, nullable=True)
    entry_oi = Column(Float, nullable=True)
    entry_volume = Column(Float, nullable=True)
    entry_bid = Column(Float, nullable=True)
    entry_ask = Column(Float, nullable=True)
    entry_underlying_spot = Column(Float, nullable=True)
    current_iv = Column(Float, nullable=True)
    current_delta = Column(Float, nullable=True)
    current_theta = Column(Float, nullable=True)
    current_underlying_spot = Column(Float, nullable=True)


class TradeProposal(Base):
    """Propose->approve->open flow — one row per candidate trade awaiting a decision."""
    __tablename__ = "trade_proposals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    proposal_id = Column(String, unique=True, nullable=False, index=True)
    call_id = Column(String, ForeignKey("brain_calls.call_id"), unique=True, nullable=False)
    asset_class = Column(String, nullable=False)
    ticker = Column(String, nullable=False)
    direction = Column(String, nullable=False)
    proposed_entry_price = Column(Float, nullable=False)
    proposed_stop = Column(Float, nullable=True)
    proposed_target = Column(Float, nullable=True)
    instrument_summary = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending", index=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    decided_at = Column(DateTime, nullable=True)
    resulting_trade_id = Column(String, ForeignKey("paper_trades.trade_id"), nullable=True)


class ShadowSignal(Base):
    """
    A signal the filters SKIPPED (tier gate, regime gate). We record it with
    its would-be entry/stop/target and later replay historical candles to
    determine the hypothetical outcome — so we can measure whether the filters
    are actually helping or throwing away winners.
    """
    __tablename__ = "shadow_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    call_id = Column(String, index=True)
    ticker = Column(String, nullable=False)
    direction = Column(String, nullable=False)
    skip_reason = Column(String, nullable=False, index=True)  # 'tier' | 'regime'
    conflict_bucket = Column(String, nullable=True)
    conviction = Column(Float, nullable=True)
    price_at_signal = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    horizon_days = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    # Resolution (filled in later by candle replay):
    status = Column(String, nullable=False, default="pending", index=True)  # pending|win|loss|expired|unresolved
    hypothetical_return_pct = Column(Float, nullable=True)
    resolved_at = Column(DateTime, nullable=True)


class TokenUsageLog(Base):
    """One row per LLM API call — token counts + cost for the day-end report."""
    __tablename__ = "token_usage_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True, nullable=False)
    agent_name = Column(String, nullable=False)
    call_purpose = Column(String, nullable=False)
    ticker = Column(String, nullable=True)
    asset_class = Column(String, nullable=True)
    signal_timestamp = Column(DateTime, nullable=True)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    prompt_tokens = Column(Integer, nullable=False)
    completion_tokens = Column(Integer, nullable=False)
    total_tokens = Column(Integer, nullable=False)
    cost_usd = Column(Float, nullable=False)


class EmailLog(Base):
    """Per-email audit + dedup gate."""
    __tablename__ = "email_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sent_at = Column(DateTime, default=datetime.utcnow)
    email_type = Column(String)                 # 'instant_call' | 'daily_digest'
    recipient = Column(String)
    subject = Column(String)
    related_call_id = Column(String, nullable=True, index=True)
    digest_date = Column(String, nullable=True, index=True)
    status = Column(String)                     # 'sent' | 'error'
    error = Column(Text, nullable=True)


class PositionAnalysisRun(Base):
    """Top-level record for one POST /positions/analyse job."""
    __tablename__ = "position_analysis_runs"

    run_id = Column(String, primary_key=True)
    triggered_at = Column(DateTime, default=datetime.utcnow)
    status = Column(String, default="pending")   # pending|running|completed|error
    total_positions = Column(Integer, nullable=False)
    completed_positions = Column(Integer, default=0)
    error = Column(Text, nullable=True)
    finished_at = Column(DateTime, nullable=True)


class PositionAnalysisResult(Base):
    """Per-position verdict produced by one analysis run."""
    __tablename__ = "position_analysis_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String, ForeignKey("position_analysis_runs.run_id"), index=True)
    trade_id = Column(String, index=True)        # soft ref — no cascade
    ticker = Column(String)
    direction = Column(String)
    asset_class = Column(String)
    entry_price = Column(Float, nullable=True)
    current_price = Column(Float, nullable=True)
    unrealized_pnl_inr = Column(Float, nullable=True)
    days_open = Column(Integer, nullable=True)
    original_conviction = Column(Float, nullable=True)
    updated_conviction = Column(Float, nullable=True)
    action = Column(String, nullable=True)       # HOLD|EXIT|REVERSE
    reasoning = Column(Text, nullable=True)
    changes_json = Column(Text, nullable=True)   # JSON list[str]
    note = Column(String, nullable=True)
    analysed_at = Column(DateTime, nullable=True)
    error = Column(Text, nullable=True)


class PositionSnapshot(Base):
    """Daily indicator + news state for one open position.

    Phase-2 groundwork. Nothing reads this yet — it exists so that an
    indicator- or news-confirmed exit can eventually be backtested. Today that
    is impossible: position_analysis_results, stock_analyses and news_articles
    are all empty, and scan_results holds one-off scans rather than a
    per-position time series.

    One row per (trade_id, snapshot_date), written on the first mark of each
    day by mark_to_market.
    """
    __tablename__ = "position_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_id = Column(String, index=True)      # soft ref — no cascade
    ticker = Column(String, index=True)
    snapshot_date = Column(Date, index=True)
    captured_at = Column(DateTime, default=datetime.utcnow)

    # Technicals — all nullable; an unpriceable ticker still records position state.
    rsi = Column(Float, nullable=True)
    macd_histogram = Column(Float, nullable=True)
    sma_50_distance_pct = Column(Float, nullable=True)
    atr_pct = Column(Float, nullable=True)
    volume_trend = Column(String, nullable=True)

    # News over the trailing 24h.
    news_count_24h = Column(Integer, nullable=True)
    news_sentiment = Column(Float, nullable=True)

    # Position state at capture time.
    unrealized_pnl_inr = Column(Float, nullable=True)
    mfe_inr = Column(Float, nullable=True)
    mae_inr = Column(Float, nullable=True)
    days_open = Column(Integer, nullable=True)


class SandboxOrder(Base):
    """Append-only event log of Upstox sandbox order attempts.

    One row per mirror_open / mirror_close call. status is 'sent' or 'error'.
    Failed mirrors live here for triage; we never auto-retry (best-effort by design).
    """
    __tablename__ = "sandbox_orders"

    id = Column(Integer, primary_key=True, index=True)
    trade_id = Column(String, ForeignKey("paper_trades.trade_id"), index=True)
    action = Column(String, nullable=False)            # 'open' | 'close'
    instrument_key = Column(String, nullable=False)
    quantity = Column(Integer, nullable=False)
    transaction_type = Column(String, nullable=False)  # 'BUY' | 'SELL'
    status = Column(String, nullable=False)            # 'sent' | 'error'
    upstox_order_id = Column(String, nullable=True)
    error_msg = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


def _additive_sqlite_migration():
    """
    Bring an existing SQLite test.db forward without dropping data.

    SQLAlchemy's create_all is idempotent for tables but does NOT add columns
    to existing tables. Whenever we add a nullable column to a model we need
    to ALTER TABLE ADD COLUMN here so the running paper_trades / brain_calls
    history isn't lost. Each entry is (table, column, ddl_type).
    """
    additive = [
        ("paper_trades", "entry_iv", "FLOAT"),
        ("paper_trades", "entry_delta", "FLOAT"),
        ("paper_trades", "entry_gamma", "FLOAT"),
        ("paper_trades", "entry_theta", "FLOAT"),
        ("paper_trades", "entry_vega", "FLOAT"),
        ("paper_trades", "entry_oi", "FLOAT"),
        ("paper_trades", "entry_volume", "FLOAT"),
        ("paper_trades", "entry_bid", "FLOAT"),
        ("paper_trades", "entry_ask", "FLOAT"),
        ("paper_trades", "entry_underlying_spot", "FLOAT"),
        ("paper_trades", "current_iv", "FLOAT"),
        ("paper_trades", "current_delta", "FLOAT"),
        ("paper_trades", "current_theta", "FLOAT"),
        ("paper_trades", "current_underlying_spot", "FLOAT"),
        ("paper_trades", "mfe_inr", "FLOAT"),
        ("paper_trades", "mae_inr", "FLOAT"),
    ]
    with engine.begin() as conn:
        for table, col, ddl in additive:
            from sqlalchemy import text
            existing = conn.exec_driver_sql(
                f"PRAGMA table_info({table})"
            ).fetchall()
            cols = {row[1] for row in existing}
            if col not in cols:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db():
    """Initialize the database schema."""
    Base.metadata.create_all(bind=engine)
    if DATABASE_URL.startswith("sqlite"):
        _additive_sqlite_migration()
    print(f"Database initialized: {DATABASE_URL}")


def get_db():
    """Dependency for FastAPI — yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
