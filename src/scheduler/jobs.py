"""
The 4 scheduler jobs.

Each job is a top-level function. Each opens its own DB session and writes a
SchedulerJobRun row to record what happened. Per-item failures inside a job
are caught and logged so one bad article/ticker doesn't poison the whole run.
"""
import json
import logging
import time
from datetime import datetime
from uuid import uuid4

from src.agents.market_scanner import MarketScanner
from src.brain.news_ingestion import ingest_all
from src.brain.orchestrator import run_brain_for_article
from src.data.database import (
    BrainCall, SessionLocal, SchedulerJobRun,
)
from src.scheduler import sectors as sector_module
from src.scheduler.sectors import (
    get_active_sectors, sector_for_ticker, TICKER_TO_SECTOR,
)


logger = logging.getLogger(__name__)


def news_poll_job():
    """Pull from all news sources -> run brain on each -> tag emitted calls with sector."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="news_poll")
    db.add(run); db.commit()
    try:
        articles = ingest_all(db)
        emitted_total = 0
        for article in articles:
            try:
                ids = run_brain_for_article(article, db)
                for cid in ids:
                    call = db.query(BrainCall).filter_by(call_id=cid).one()
                    call.sector = sector_module.sector_for_ticker(call.ticker)
                    # generated_by stays default 'news_event'
                db.commit()
                emitted_total += len(ids)
            except Exception as e:
                logger.exception(f"article {article.article_id} failed: {e}")
                # Continue with next article.
        run.status = "success"
        run.summary = f"{len(articles)} articles, {emitted_total} calls emitted"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("news_poll fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def _tickers_for_sector(sector: str) -> list[str]:
    """Return all tickers in TICKER_TO_SECTOR mapped to this sector."""
    return [t for t, s in TICKER_TO_SECTOR.items() if s == sector]


def _emit_proactive_call(db, scan_result: dict, sector: str) -> None:
    """Persist a proactive-scan result as a BrainCall row.

    scan_result shape (from MarketScanner.run_scan):
      {ticker, final_score, recommendation, trend, reasoning, ...}
    """
    rec = scan_result
    call_id = uuid4().hex
    row = BrainCall(
        call_id=call_id,
        article_id=f"proactive-{sector}-{int(time.time())}",  # Synthetic article_id
        ticker=rec["ticker"],
        direction=rec.get("recommendation", "HOLD"),
        entry_price="market",
        entry_window="next session open",
        time_horizon_days=10,
        reasoning=rec.get("reasoning", ""),
        tier_depth=1,
        tier_conflict="Confirmed",  # Proactive scans are technicals-driven
        conviction=min(1.0, rec.get("final_score", 5.0) / 10.0),
        ripple_chain_json=json.dumps(["proactive sector scan"]),
        source_news_json="[]",
        per_asset_snapshot_json=json.dumps({
            "trend": rec.get("trend"),
            "final_score": rec.get("final_score"),
        }),
        thesis_id=uuid4().hex,
        emit_market_state="closed",
        data_freshness="from_close",
        hour_bucket=int(time.time() // 3600),
        sector=sector,
        generated_by="proactive",
    )
    db.add(row)
    db.commit()


def proactive_scan_job():
    """For each active sector, run MarketScanner and emit BUY/SELL calls."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="proactive_scan")
    db.add(run); db.commit()
    summaries: list[str] = []
    had_failure = False
    try:
        active = get_active_sectors(db)
        for sector in active:
            tickers = _tickers_for_sector(sector)
            if not tickers:
                summaries.append(f"{sector}: 0 tickers")
                continue
            try:
                scanner = MarketScanner(tickers)
                results = scanner.run_scan() or []
                emitted = 0
                for r in results:
                    if r.get("recommendation") in ("BUY", "SELL") \
                       and r.get("final_score", 5.0) >= 6.5:
                        _emit_proactive_call(db, r, sector)
                        emitted += 1
                summaries.append(f"{sector}: {emitted} calls")
            except Exception as e:
                logger.exception(f"proactive scan for {sector} failed: {e}")
                summaries.append(f"{sector}: failed ({e})")
                had_failure = True
        run.status = "partial" if had_failure else "success"
        run.summary = "; ".join(summaries) if summaries else "no active sectors"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("proactive_scan fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def thesis_expiry_job():
    """Stub — implemented in Task 6."""
    pass


def cache_cleanup_job():
    """Stub — implemented in Task 6."""
    pass
