"""Tests for portfolio_snapshot_job — the 2-hourly dashboard screenshot email."""
import os
from datetime import datetime

import pytest

import src.notifier.jobs as jobs
from src.data.database import PaperTrade, SchedulerJobRun


@pytest.fixture(autouse=True)
def _db(in_memory_db, monkeypatch):
    monkeypatch.setattr(jobs, "SessionLocal", lambda: in_memory_db)
    return in_memory_db


def _seed_open_trade(db, pnl=1500.0, notional=10000.0):
    db.add(PaperTrade(
        trade_id=f"t{pnl}", call_id=f"c{pnl}", ticker="X.NS", direction="BUY",
        status="open", asset_class="equity", entry_price=100.0, quantity=10,
        notional_inr=notional, unrealized_pnl_inr=pnl, opened_at=datetime.utcnow(),
    ))
    db.commit()


def _capture_ok(path):
    """Stand-in for the subprocess: writes a byte so the file exists."""
    with open(path, "wb") as f:
        f.write(b"\x89PNG")
    return True


def test_emails_the_screenshot_on_success(_db, monkeypatch):
    _seed_open_trade(_db)
    sent = {}
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: _capture_ok(p))
    monkeypatch.setattr(jobs, "send_html_email_with_image",
                        lambda s, h, t, img: sent.update(subject=s, html=h, img=img))

    jobs.portfolio_snapshot_job()

    assert sent, "no email was sent"
    assert sent["img"].endswith(".png")


def test_no_email_when_the_capture_fails(_db, monkeypatch):
    """Frontend down or chromium crashed — stay silent rather than mail junk."""
    _seed_open_trade(_db)
    sent = []
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: False)
    monkeypatch.setattr(jobs, "send_html_email_with_image",
                        lambda *a, **k: sent.append(1))

    jobs.portfolio_snapshot_job()

    assert sent == []


def test_capture_failure_does_not_raise(_db, monkeypatch):
    """This runs inside the live trading scheduler. It must never propagate."""
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: False)
    jobs.portfolio_snapshot_job()  # must not raise


def test_email_failure_does_not_raise(_db, monkeypatch):
    _seed_open_trade(_db)
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: _capture_ok(p))

    def boom(*a, **k):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(jobs, "send_html_email_with_image", boom)
    jobs.portfolio_snapshot_job()  # must not raise


def test_temp_png_is_cleaned_up(_db, monkeypatch):
    _seed_open_trade(_db)
    paths = {}
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess",
                        lambda url, p: paths.update(p=p) or _capture_ok(p))
    monkeypatch.setattr(jobs, "send_html_email_with_image", lambda *a, **k: None)

    jobs.portfolio_snapshot_job()

    assert not os.path.exists(paths["p"]), "temp screenshot was left behind"


def test_temp_png_is_cleaned_up_even_when_email_fails(_db, monkeypatch):
    _seed_open_trade(_db)
    paths = {}
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess",
                        lambda url, p: paths.update(p=p) or _capture_ok(p))

    def boom(*a, **k):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(jobs, "send_html_email_with_image", boom)
    jobs.portfolio_snapshot_job()

    assert not os.path.exists(paths["p"])


def test_summary_line_carries_equity_and_todays_pnl(_db, monkeypatch):
    """You asked for a one-line summary above the image, so it must be
    readable without loading the picture."""
    _seed_open_trade(_db, pnl=2500.0)
    sent = {}
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: _capture_ok(p))
    monkeypatch.setattr(jobs, "send_html_email_with_image",
                        lambda s, h, t, img: sent.update(subject=s, html=h, text=t))

    jobs.portfolio_snapshot_job()

    assert "2,500" in sent["text"] or "2500" in sent["text"]
    assert "quity" in sent["text"]           # "Equity"/"equity"


def test_html_references_the_inline_image_cid(_db, monkeypatch):
    """A cid mismatch shows a broken image in the client."""
    from src.notifier.email_sender import PORTFOLIO_IMAGE_CID
    _seed_open_trade(_db)
    sent = {}
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: _capture_ok(p))
    monkeypatch.setattr(jobs, "send_html_email_with_image",
                        lambda s, h, t, img: sent.update(html=h))

    jobs.portfolio_snapshot_job()

    assert f"cid:{PORTFOLIO_IMAGE_CID}" in sent["html"]


def test_records_a_scheduler_job_run(_db, monkeypatch):
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: _capture_ok(p))
    monkeypatch.setattr(jobs, "send_html_email_with_image", lambda *a, **k: None)

    jobs.portfolio_snapshot_job()

    run = (_db.query(SchedulerJobRun)
              .filter_by(job_name="portfolio_snapshot").one())
    assert run.status == "success"
    assert run.finished_at is not None


def test_failed_capture_is_recorded_on_the_job_run(_db, monkeypatch):
    monkeypatch.setattr(jobs, "_run_screenshot_subprocess", lambda url, p: False)

    jobs.portfolio_snapshot_job()

    run = (_db.query(SchedulerJobRun)
              .filter_by(job_name="portfolio_snapshot").one())
    assert run.status == "error"
    assert "capture" in (run.summary or run.error or "").lower()
