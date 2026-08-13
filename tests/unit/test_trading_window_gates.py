"""
Entry-timing gates: don't trade the opening auction, don't trade stale news.

Ledger evidence (307 closed equity trades, 07-27 to 08-11):

    entry 09:00-10:00   n=124   -8,682   win 33%
    entry 10:00-close   n=183     +776   win 52%

    news <6h old at entry    kept 250   -1,186   win 50%
    news >=6h old at entry   dropped 127  -8,184

The first hour is the entire equity loss, and the calls driving it ride on news
that averaged 14.7 hours old — `news_poll` runs 24/7 and the whole overnight
backlog was being dumped into the opening auction at a price that had already
moved to absorb it.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import src.notifier.jobs as jobs
from src.scheduler.scheduler import start, stop


IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(autouse=True)
def _stop_scheduler():
    yield
    stop()


def _trigger(job_id, monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty", lambda: None)
    sched = start(embedded_in_api=True)
    job = {j.id: j for j in sched.get_jobs()}[job_id]
    return job.trigger


def test_instant_emit_does_not_fire_during_the_opening_auction(monkeypatch):
    """09:15-09:59 is the worst window in the ledger. Nothing may fire there."""
    trigger = _trigger("instant_emit", monkeypatch)
    # A Wednesday, just before the open.
    prev = datetime(2026, 8, 12, 8, 0, tzinfo=IST)
    nxt = trigger.get_next_fire_time(None, prev)

    assert nxt.hour >= 10, f"instant_emit fired at {nxt:%H:%M}, inside the auction"


def test_instant_emit_still_covers_the_rest_of_the_session(monkeypatch):
    """The profitable 10:00-15:30 window must be untouched."""
    trigger = _trigger("instant_emit", monkeypatch)
    prev = datetime(2026, 8, 12, 14, 0, tzinfo=IST)
    nxt = trigger.get_next_fire_time(None, prev)

    assert nxt.hour == 14
    assert nxt.date() == prev.date()


def test_mcx_evening_cron_is_unaffected(monkeypatch):
    """MCX trades a different session; the NSE auction finding says nothing
    about it."""
    trigger = _trigger("instant_emit_mcx", monkeypatch)
    prev = datetime(2026, 8, 12, 15, 0, tzinfo=IST)
    nxt = trigger.get_next_fire_time(None, prev)

    assert nxt.hour == 16


# ---------- news staleness ----------

def _call(hours_old):
    class C:
        timestamp = datetime.utcnow() - timedelta(hours=hours_old)
    return C()


def test_fresh_news_passes_the_staleness_gate(monkeypatch):
    monkeypatch.setattr(jobs, "MAX_NEWS_AGE_HOURS", 6.0)
    assert jobs._is_stale_news(_call(0.5)) is False


def test_overnight_news_is_rejected(monkeypatch):
    """The median morning entry rode 14.7h-old news."""
    monkeypatch.setattr(jobs, "MAX_NEWS_AGE_HOURS", 6.0)
    assert jobs._is_stale_news(_call(14.7)) is True


def test_staleness_boundary_is_exclusive(monkeypatch):
    monkeypatch.setattr(jobs, "MAX_NEWS_AGE_HOURS", 6.0)
    assert jobs._is_stale_news(_call(5.9)) is False
    assert jobs._is_stale_news(_call(6.1)) is True


def test_call_without_a_timestamp_is_not_dropped(monkeypatch):
    """Unknown age is not evidence of staleness — fail open, like the regime
    filter does."""
    monkeypatch.setattr(jobs, "MAX_NEWS_AGE_HOURS", 6.0)

    class C:
        timestamp = None

    assert jobs._is_stale_news(C()) is False


def test_gate_can_be_disabled_with_zero(monkeypatch):
    monkeypatch.setattr(jobs, "MAX_NEWS_AGE_HOURS", 0.0)
    assert jobs._is_stale_news(_call(72.0)) is False
