"""Tests for the token_usage_report_job scheduler job."""
from datetime import datetime
from unittest.mock import MagicMock, patch


def _make_token_row(agent="decision_agent", tokens=200, cost=0.00002):
    r = MagicMock()
    r.created_at = datetime.utcnow()
    r.agent_name = agent
    r.total_tokens = tokens
    r.cost_usd = cost
    return r


def test_job_skips_when_no_rows(tmp_path):
    """If there are no TokenUsageLog rows today, job exits with 'skipped' summary."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    FakeSession = sessionmaker(bind=engine)

    with patch("src.notifier.jobs.SessionLocal", FakeSession):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    db = FakeSession()
    from src.data.database import SchedulerJobRun
    run = db.query(SchedulerJobRun).filter_by(job_name="token_usage_report").first()
    assert run is not None
    assert run.status == "success"
    assert "skipped" in (run.summary or "")
    db.close()


def test_job_writes_and_emails_when_rows_present(tmp_path):
    """Job calls write_token_usage_report and send_email_with_attachment when rows exist."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    FakeSession = sessionmaker(bind=engine)

    # Seed a token usage row for today
    db = FakeSession()
    db.add(TokenUsageLog(
        agent_name="decision_agent", call_purpose="stock decision",
        ticker="RELIANCE", asset_class="NSE",
        provider="gemini", model="gemini-2.5-flash-lite",
        prompt_tokens=100, completion_tokens=50, total_tokens=150,
        cost_usd=0.00002,
    ))
    db.commit()
    db.close()

    written = []
    emailed = []

    with patch("src.notifier.jobs.SessionLocal", FakeSession), \
         patch("src.notifier.jobs.write_token_usage_report",
               side_effect=lambda rows, path: written.append(len(rows))), \
         patch("src.notifier.jobs.send_email_with_attachment",
               side_effect=lambda *a, **k: emailed.append(a[0])), \
         patch.dict("os.environ", {"TOKEN_REPORT_PATH": str(tmp_path / "report.xlsx"),
                                    "EMAIL_RECIPIENT": "test@example.com",
                                    "GMAIL_SENDER_EMAIL": "s@x.com",
                                    "GMAIL_APP_PASSWORD": "abcdefghijklmnop"}):
        from src.notifier.jobs import token_usage_report_job
        token_usage_report_job()

    assert len(written) == 1
    assert written[0] == 1  # one row
    assert len(emailed) == 1
    assert "Token Usage" in emailed[0]
