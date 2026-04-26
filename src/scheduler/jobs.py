"""
The 4 scheduler jobs.

Each job is a top-level function. Each opens its own DB session and writes a
SchedulerJobRun row to record what happened. Per-item failures inside a job
are caught and logged so one bad article/ticker doesn't poison the whole run.
"""
import logging
from datetime import datetime

from src.brain.news_ingestion import ingest_all
from src.brain.orchestrator import run_brain_for_article
from src.data.database import (
    BrainCall, SessionLocal, SchedulerJobRun,
)
from src.scheduler import sectors as sector_module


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


def proactive_scan_job():
    """Stub — implemented in Task 5."""
    pass


def thesis_expiry_job():
    """Stub — implemented in Task 6."""
    pass


def cache_cleanup_job():
    """Stub — implemented in Task 6."""
    pass
