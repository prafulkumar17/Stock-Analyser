"""Shared test fixtures for the brain test suite."""
import json
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.data.database import Base


@pytest.fixture(autouse=True)
def _block_real_emails(monkeypatch):
    """Hard guarantee: no test ever sends a real Gmail SMTP message.

    Found 2026-04-29 — tests/integration/test_phase4c_e2e.py seeds 60
    high-conviction equity BrainCalls and runs instant_emit_job; without
    a local mock, every call met _is_instant_criteria and dispatched a
    real email through the production Gmail account, ~60 emails per run.
    Per-test mocks are easy to forget, so guard at the conftest level.

    Patches both bindings:
      - src.notifier.email_sender.send_html_email (the source)
      - src.notifier.jobs.send_html_email (the binding inside jobs.py,
        imported at module load — patching the source alone misses it)

    Tests that want to verify email content can re-patch with their own
    capture function inside the test body; that overrides this no-op
    because monkeypatch is LIFO-restored.
    """
    monkeypatch.setattr("src.notifier.email_sender.send_html_email",
                        lambda *a, **k: None)
    monkeypatch.setattr("src.notifier.jobs.send_html_email",
                        lambda *a, **k: None)


class _NoCloseSession(Session):
    """Session subclass that turns close() into a no-op.

    Jobs own their DB session lifecycle and call db.close() when done.
    When a test monkeypatches SessionLocal to return the shared in-memory
    session, the job's db.close() would invalidate the session and break
    subsequent in_memory_db.refresh(obj) calls in the test.  Making close()
    a no-op keeps the session (and its identity map) alive for the duration
    of the test while still honouring any commits / rollbacks the job performs.
    """
    def close(self) -> None:  # type: ignore[override]
        pass  # intentional no-op for test isolation


@pytest.fixture
def in_memory_db():
    """Fresh in-memory SQLite DB per test, with all tables created.

    Uses StaticPool so the single in-memory connection is shared across
    threads (needed when FastAPI TestClient dispatches endpoints to a
    worker thread while the test monkeypatches SessionLocal to return
    this session).
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, class_=_NoCloseSession)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.expunge_all()
        engine.dispose()


class FakeLLM:
    """
    Test double for the Gemini LLM. Returns scripted responses keyed by
    a substring of the prompt. Deterministic and free.

    Usage:
        fake = FakeLLM()
        fake.script("Iran strikes oil tankers", '{"event": "...", "tier_1": [...]}')
        result = fake.invoke([HumanMessage(content="...Iran strikes oil tankers...")])
        # result.content is the scripted JSON
    """
    def __init__(self):
        self._scripts: dict[str, str] = {}
        self._default: str | None = None
        self.calls: list[str] = []

    def script(self, prompt_substring: str, response: str) -> None:
        self._scripts[prompt_substring] = response

    def set_default(self, response: str) -> None:
        self._default = response

    def invoke(self, messages: list) -> Any:
        full_prompt = "\n".join(getattr(m, "content", str(m)) for m in messages)
        self.calls.append(full_prompt)
        for substr, resp in self._scripts.items():
            if substr in full_prompt:
                mock = MagicMock()
                mock.content = resp
                return mock
        if self._default is not None:
            mock = MagicMock()
            mock.content = self._default
            return mock
        raise AssertionError(
            f"FakeLLM has no script for prompt:\n{full_prompt[:500]}..."
        )


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def patched_llm(monkeypatch, fake_llm):
    """Patches src.ai.llm_provider.get_llm to return the FakeLLM."""
    monkeypatch.setattr("src.ai.llm_provider.get_llm", lambda *a, **k: fake_llm)
    monkeypatch.setattr("src.ai.llm_provider.get_llm_for_reasoning", lambda *a, **k: fake_llm)
    monkeypatch.setattr("src.ai.llm_provider.get_llm_for_summarization", lambda *a, **k: fake_llm)
    return fake_llm


def pytest_addoption(parser):
    parser.addoption(
        "--use-real-llm",
        action="store_true",
        default=False,
        help="Enable LLM regression tests against the real Gemini API",
    )
