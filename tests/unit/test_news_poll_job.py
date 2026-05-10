"""Tests for the news_poll job."""
from unittest.mock import patch
from uuid import uuid4

from src.brain.rate_limiter import BrainRateLimitedError
from src.brain.schemas import (
    Article, Call, NewsSource, PerAssetSnapshot,
)
from src.data.database import BrainCall, SchedulerJobRun
from src.scheduler import jobs as jobs_module
from src.scheduler.jobs import news_poll_job


def _sample_article(aid="a1", title="x"):
    return Article(article_id=aid, source="rss", title=title, url="u",
                   published_at="t", summary="")


def _seed_brain_call(db, call_id, ticker="TCS.NS", article_id="a1"):
    """Create a BrainCall row directly in the DB (simulates what the brain emitted)."""
    row = BrainCall(
        call_id=call_id, article_id=article_id, ticker=ticker, direction="BUY",
        entry_price="x", entry_window="x", time_horizon_days=5, reasoning="x",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.8,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        hour_bucket=12345,
    )
    db.add(row); db.commit()
    return row


def test_news_poll_tags_emitted_calls_with_sector(in_memory_db, monkeypatch):
    """Each emitted call should get sector populated from sector_for_ticker()."""
    article = _sample_article(aid="a1", title="TCS Q4")

    def fake_run_brain(art, db):
        cid = uuid4().hex
        _seed_brain_call(db, cid, ticker="TCS.NS", article_id=art.article_id)
        return [cid]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [article])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)

    news_poll_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1
    assert rows[0].sector == "IT"


def test_news_poll_records_run_with_summary(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article",
                        lambda a, db: [])

    news_poll_job()

    runs = in_memory_db.query(SchedulerJobRun).filter_by(job_name="news_poll").all()
    assert len(runs) == 1
    assert runs[0].status == "success"
    assert "0 articles" in runs[0].summary
    assert runs[0].finished_at is not None


def test_news_poll_continues_on_per_article_failure(in_memory_db, monkeypatch):
    """One bad article must not poison the batch."""
    a1 = _sample_article(aid="a1", title="x")
    a2 = _sample_article(aid="a2", title="y")

    def fake_run_brain(art, db):
        if art.article_id == "a1":
            raise RuntimeError("boom")
        cid = uuid4().hex
        _seed_brain_call(db, cid, ticker="TCS.NS", article_id=art.article_id)
        return [cid]

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: [a1, a2])
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)

    news_poll_job()

    rows = in_memory_db.query(BrainCall).all()
    assert len(rows) == 1  # only a2's call
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"
    assert "2 articles" in runs[0].summary
    assert "1 calls emitted" in runs[0].summary


def test_news_poll_circuit_breaks_on_consecutive_rate_limits(
    in_memory_db, monkeypatch
):
    """N consecutive BrainRateLimitedError raises should abort the loop."""
    arts = [_sample_article(aid=f"a{i}", title="x") for i in range(20)]
    seen: list[str] = []

    def fake_run_brain(art, db):
        seen.append(art.article_id)
        raise BrainRateLimitedError("rate-limited")

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: arts)
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)
    monkeypatch.setattr(jobs_module, "NEWS_POLL_RATE_LIMIT_BREAK", 3)

    news_poll_job()

    # Should have stopped after the 3rd rate-limit, not processed all 20.
    assert len(seen) == 3
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"
    assert "rate_limit_circuit_break" in runs[0].summary
    assert "20 articles" in runs[0].summary
    assert "0 processed" in runs[0].summary


def test_news_poll_resets_rate_limit_counter_on_success(
    in_memory_db, monkeypatch
):
    """A successful article between rate-limits should NOT trip the breaker."""
    arts = [_sample_article(aid=f"a{i}", title="x") for i in range(6)]
    sequence = iter([
        BrainRateLimitedError("rl"),
        BrainRateLimitedError("rl"),
        None,  # success
        BrainRateLimitedError("rl"),
        BrainRateLimitedError("rl"),
        None,  # success — keeps the counter from reaching 3
    ])

    def fake_run_brain(art, db):
        outcome = next(sequence)
        if isinstance(outcome, Exception):
            raise outcome
        return []  # success with 0 emitted calls

    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: arts)
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)
    monkeypatch.setattr(jobs_module, "NEWS_POLL_RATE_LIMIT_BREAK", 3)

    news_poll_job()

    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"
    assert "rate_limit_circuit_break" not in runs[0].summary
    assert "6 articles" in runs[0].summary


def test_news_poll_stops_when_budget_exceeded(in_memory_db, monkeypatch):
    """Wall-clock budget should stop iteration even if articles remain."""
    arts = [_sample_article(aid=f"a{i}", title="x") for i in range(50)]
    seen: list[str] = []

    def fake_run_brain(art, db):
        seen.append(art.article_id)
        return []

    # Force the budget effectively to zero — first deadline-check exits.
    monkeypatch.setattr(jobs_module, "NEWS_POLL_BUDGET_SEC", 0)
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr("src.scheduler.jobs.ingest_all", lambda db: arts)
    monkeypatch.setattr("src.scheduler.jobs.run_brain_for_article", fake_run_brain)

    news_poll_job()

    # Budget=0 means the first deadline check fires before any article runs.
    assert seen == []
    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "success"
    assert "budget_exceeded" in runs[0].summary
    assert "50 articles" in runs[0].summary


def test_news_poll_marks_run_error_on_fatal_failure(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.scheduler.jobs.SessionLocal", lambda: in_memory_db)
    monkeypatch.setattr(
        "src.scheduler.jobs.ingest_all",
        lambda db: (_ for _ in ()).throw(RuntimeError("DB connection lost")),
    )

    news_poll_job()  # must not raise

    runs = in_memory_db.query(SchedulerJobRun).all()
    assert runs[0].status == "error"
    assert "DB connection lost" in runs[0].error
