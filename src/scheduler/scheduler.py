"""
APScheduler factory + start/stop lifecycle.

Two ways to invoke `start()`:
- embedded_in_api=True  -> called from FastAPI startup hook (in-process)
- embedded_in_api=False -> called from `python -m src.scheduler.worker`

Both modes register the same 18 jobs (19 add_job calls including the duplicate instant_emit) — Phases 2-4b-iii+token+proposal-expiry: news_poll, proactive_scan,
thesis_expiry, cache_cleanup, instant_emit, mark_to_market, daily_digest,
thesis_reeval, option_translation, option_proactive, commodity_emit,
commodity_proactive, mcx_universe_refresh, token_usage_report,
proposal_expiry, portfolio_snapshot) against the same in-process BackgroundScheduler.
The flag is purely for reporting via /scheduler/status.
"""
from typing import Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger


IST = ZoneInfo("Asia/Kolkata")


_scheduler: Optional[BackgroundScheduler] = None
_embedded_in_api: bool = False


def get_scheduler() -> Optional[BackgroundScheduler]:
    return _scheduler


def is_embedded_in_api() -> bool:
    return _embedded_in_api


def _seed_active_sectors_if_empty() -> None:
    """Hook out for testing — wraps the DB-touching seed call."""
    from src.data.database import SessionLocal
    from src.scheduler.sectors import seed_active_sectors_if_empty
    db = SessionLocal()
    try:
        seed_active_sectors_if_empty(db)
    finally:
        db.close()


def start(embedded_in_api: bool = True) -> BackgroundScheduler:
    """
    Initialise and start the BackgroundScheduler with all 18 jobs.

    Idempotent: a second call returns the existing scheduler.
    """
    global _scheduler, _embedded_in_api
    if _scheduler is not None:
        return _scheduler

    _embedded_in_api = embedded_in_api

    # Lazy import to avoid circular: jobs.py imports from this module
    from src.scheduler.jobs import (
        news_poll_job, proactive_scan_job,
        thesis_expiry_job, cache_cleanup_job,
    )

    sched = BackgroundScheduler(timezone=IST)
    sched.add_job(
        news_poll_job,
        IntervalTrigger(minutes=15),
        id="news_poll",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        proactive_scan_job,
        CronTrigger(hour=16, minute=0, timezone=IST),
        id="proactive_scan",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        thesis_expiry_job,
        CronTrigger(hour=4, minute=0, timezone=IST),
        id="thesis_expiry",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        cache_cleanup_job,
        CronTrigger(hour=4, minute=30, timezone=IST),
        id="cache_cleanup",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Phase 3 jobs
    from src.notifier.jobs import (
        instant_emit_job, mark_to_market_job, daily_digest_job,
        thesis_reeval_job,
    )

    # Market-hours gate: instant_emit opens paper trades and sends actionable
    # emails. After 15:30 IST these would land at stale (close-of-day) prices
    # and can't be executed until 09:15 next session — meaning every after-hours
    # open silently absorbs the overnight gap. Constrain to NSE market hours.
    # news_poll keeps running 24/7 so brain_calls still accumulate from
    # after-hours news; they're picked up by the next instant_emit tick after open.
    #
    # Starts at 10:00, not 09:00. The opening auction was the entire equity
    # loss in the ledger — entries between 09:00 and 10:00 returned -8,682 over
    # 124 trades at a 33% win rate, while 10:00-close returned +776 over 183 at
    # 52%. `news_poll` accumulates overnight calls 24/7 and this job was
    # emptying that backlog into the auction, where the gap had already priced
    # it in. The 45 minutes of extra latency costs nothing on a multi-day
    # horizon; MAX_NEWS_AGE_HOURS in jobs.py drops what has genuinely gone off.
    sched.add_job(
        instant_emit_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="10-15",
            minute="*/5",
            timezone=IST,
        ),
        id="instant_emit",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    # MCX evening session (15:30-23:30 IST) coverage. Reuses instant_emit_job
    # with mcx_only=True so MCX_* BrainCalls landing after NSE close still
    # open paper trades and fire soft-notify emails. Equity / option calls
    # remain gated to 9-15 IST above — they'd otherwise execute at stale
    # close-of-day prices.
    sched.add_job(
        instant_emit_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="16-23",
            minute="*/5",
            timezone=IST,
        ),
        id="instant_emit_mcx",
        kwargs={"mcx_only": True},
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    # Mark-to-market every 5 min Mon-Fri 09:00-23:55 IST. Window covers both
    # NSE/NFO equity+option session (09:15-15:30) and the MCX commodity session
    # (09:00-23:30 for non-agri metals/energy). During 15:30-23:30 the equity
    # and option ticks are no-ops (yfinance returns close, cache amortizes) but
    # commodity positions get their stop/target evaluated against real LTPs.
    sched.add_job(
        mark_to_market_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="9-23",
            minute="*/5",
            timezone=IST,
        ),
        id="mark_to_market",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        daily_digest_job,
        CronTrigger(hour=16, minute=30, timezone=IST),
        id="daily_digest",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    # Thesis re-evaluation — ONCE daily at 15:45 IST (after NSE close), Mon-Fri.
    # Slowed from every-15-min to let multi-day swing trades breathe: price-based
    # stop/target exits still fire promptly via mark_to_market (every 5 min);
    # thesis_reeval only asks "has the fundamental story changed?", which is a
    # daily question, not an intraday one. A MIN_HOLD guard in the job skips
    # trades younger than THESIS_REEVAL_MIN_HOLD_HOURS, and REVERSE verdicts
    # exit rather than auto-flipping (see jobs.py).
    sched.add_job(
        thesis_reeval_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour=15,
            minute=45,
            timezone=IST,
        ),
        id="thesis_reeval",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Phase 4b-i jobs
    from src.options.translation_job import option_translation_job
    from src.options.proactive_job import option_proactive_job

    # NSE opens at 09:15 IST. Running from 09:00 meant the first two ticks
    # priced off pre-open quotes: the index LTP endpoint returns a stale value
    # and deep strikes have no Greeks, which is exactly how a 23350 CE got
    # picked while the chain said spot was 24176. Start at 09:20 so the
    # opening auction has settled.
    sched.add_job(
        option_translation_job,
        OrTrigger([
            # 09:20-09:55, then every 5 min through 15:55.
            CronTrigger(day_of_week="mon-fri", hour=9,
                        minute="20,25,30,35,40,45,50,55", timezone=IST),
            CronTrigger(day_of_week="mon-fri", hour="10-15",
                        minute="*/5", timezone=IST),
        ]),
        id="option_translation",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        option_proactive_job,
        # First Monday of each month at 09:30 IST.
        # APScheduler doesn't have "first Monday" directly; we use
        # CronTrigger(day='1-7', day_of_week='mon', hour=9, minute=30).
        # That fires only on the Monday that falls in days 1-7 of the month.
        CronTrigger(day="1-7", day_of_week="mon", hour=9, minute=30, timezone=IST),
        id="option_proactive",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Phase 4b-iii jobs
    from src.options.commodity_job import (
        commodity_option_emit_job, commodity_proactive_job,
    )

    # MCX non-agri (gold, silver, copper, crude, natgas) trades till 23:30 IST,
    # so commodity_emit runs through 23:55 to cover the full evening session —
    # the most liquid window for energy/metals as it overlaps US trading.
    sched.add_job(
        commodity_option_emit_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="9-23",
            minute="*/5",
            timezone=IST,
        ),
        id="commodity_emit",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    sched.add_job(
        commodity_proactive_job,
        # First Monday of each month at 09:30 IST — same idiom as option_proactive
        CronTrigger(day="1-7", day_of_week="mon", hour=9, minute=30, timezone=IST),
        id="commodity_proactive",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Portfolio dashboard screenshot, emailed every 2 hours 09:00-23:00 IST
    # Mon-Fri (8/day). Spans both the NSE session and the MCX evening session;
    # nothing overnight or at weekends when the book doesn't move.
    from src.notifier.jobs import portfolio_snapshot_job

    sched.add_job(
        portfolio_snapshot_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="9-23/2",
            minute=0,
            timezone=IST,
        ),
        id="portfolio_snapshot",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # MCX universe refresh — 09:00 IST on the 1st of every month
    from src.services.mcx_rollover_job import mcx_universe_refresh_job

    sched.add_job(
        mcx_universe_refresh_job,
        CronTrigger(day="1", hour=9, minute=0, timezone=IST),
        id="mcx_universe_refresh",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Token usage day-end report — fires at 21:00 IST Mon-Fri, after MCX
    # evening session winds down (23:30 IST) but early enough to capture the
    # bulk of LLM calls for the trading day.
    from src.notifier.jobs import token_usage_report_job

    sched.add_job(
        token_usage_report_job,
        CronTrigger(hour=21, minute=0, day_of_week="mon-fri", timezone=IST),
        id="token_usage_report",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Weekly ledger performance & attribution scorecard — Friday 17:30 IST,
    # after the trading week closes. Emails win-rate / expectancy / drawdown /
    # NIFTY-benchmark attribution so the edge stays visible.
    from src.notifier.jobs import performance_report_job

    sched.add_job(
        performance_report_job,
        CronTrigger(day_of_week="fri", hour=17, minute=30, timezone=IST),
        id="performance_report",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Proposal expiry — fires just after each session close (NSE 15:30, MCX
    # 23:30 IST) so pending TradeProposals nobody approved go stale rather
    # than lingering as approvable-but-mispriced entries into the next day.
    from src.scheduler.jobs import proposal_expiry_job

    sched.add_job(
        proposal_expiry_job,
        CronTrigger(day_of_week="mon-fri", hour="15,23", minute=35, timezone=IST),
        id="proposal_expiry",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    # Auto-approve pending proposals into paper trades — every 10 min Mon-Fri
    # 09:00-23:55 IST. No-op unless AUTO_APPROVE_PROPOSALS=1; hands-off paper
    # validation. The global open-trade cap + risk filters still apply.
    from src.notifier.jobs import auto_approve_job

    sched.add_job(
        auto_approve_job,
        CronTrigger(
            day_of_week="mon-fri", hour="9-23", minute="*/10", timezone=IST,
        ),
        id="auto_approve",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )

    _seed_active_sectors_if_empty()
    sched.start()
    _scheduler = sched
    return sched


def stop() -> None:
    """Stop and clear the scheduler. No-op if not started."""
    global _scheduler, _embedded_in_api
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
    _embedded_in_api = False
