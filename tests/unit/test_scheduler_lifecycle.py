"""Tests for scheduler start/stop lifecycle and job registration."""
import pytest

from src.scheduler.scheduler import (
    start, stop, get_scheduler, is_embedded_in_api,
)


@pytest.fixture(autouse=True)
def stop_scheduler_after_test():
    """Ensure no scheduler is left running between tests."""
    yield
    stop()


def test_start_returns_scheduler_with_all_jobs(monkeypatch):
    # Patch seed_active_sectors_if_empty to avoid needing the real DB
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    sched = start(embedded_in_api=True)
    assert sched is not None
    job_ids = {j.id for j in sched.get_jobs()}
    assert job_ids == {
        "news_poll", "proactive_scan", "thesis_expiry", "cache_cleanup",
        "instant_emit", "instant_emit_mcx",
        "mark_to_market", "daily_digest", "thesis_reeval",
        "option_translation", "option_proactive",
        "commodity_emit", "commodity_proactive",
        "mcx_universe_refresh", "token_usage_report",
        "proposal_expiry", "performance_report", "auto_approve",
        "portfolio_snapshot",
    }


def test_start_is_idempotent(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    s1 = start(embedded_in_api=True)
    s2 = start(embedded_in_api=True)
    assert s1 is s2


def test_is_embedded_in_api_reflects_start_arg(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    start(embedded_in_api=False)
    assert is_embedded_in_api() is False


def test_stop_clears_scheduler(monkeypatch):
    monkeypatch.setattr(
        "src.scheduler.scheduler._seed_active_sectors_if_empty",
        lambda: None,
    )
    start(embedded_in_api=True)
    assert get_scheduler() is not None
    stop()
    assert get_scheduler() is None


def test_mcx_universe_refresh_job_is_registered():
    """The 1st-of-month MCX rollover job must show up in the scheduler."""
    from src.scheduler.scheduler import start, stop
    sched = start(embedded_in_api=False)
    try:
        ids = {j.id for j in sched.get_jobs()}
        assert "mcx_universe_refresh" in ids
    finally:
        stop()
