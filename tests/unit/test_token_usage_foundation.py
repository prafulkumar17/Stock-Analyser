"""Tests for token usage foundation: DB model, context vars, pricing, logger."""
import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock


def test_token_usage_log_model_exists():
    from src.data.database import TokenUsageLog
    row = TokenUsageLog(
        agent_name="test_agent",
        call_purpose="unit test",
        ticker="RELIANCE",
        asset_class="NSE",
        provider="gemini",
        model="gemini-2.5-flash-lite",
        prompt_tokens=100,
        completion_tokens=50,
        total_tokens=150,
        cost_usd=0.000015,
    )
    assert row.agent_name == "test_agent"
    assert row.total_tokens == 150


def test_token_usage_log_persists_to_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    row = TokenUsageLog(
        agent_name="fundamental_agent",
        call_purpose="financial health summary",
        ticker="TCS",
        asset_class="NSE",
        provider="openrouter",
        model="deepseek/deepseek-chat-v3-0324:free",
        prompt_tokens=200,
        completion_tokens=80,
        total_tokens=280,
        cost_usd=0.0,
    )
    db.add(row)
    db.commit()

    fetched = db.query(TokenUsageLog).filter_by(ticker="TCS").first()
    assert fetched is not None
    assert fetched.prompt_tokens == 200
    assert fetched.cost_usd == 0.0
    db.close()


def test_set_and_get_llm_context():
    from src.ai.llm_call_context import (
        LLMCallContext, set_llm_context, get_llm_context
    )
    ctx = LLMCallContext(
        agent_name="news_agent",
        call_purpose="news sentiment",
        ticker="GOLD",
        asset_class="MCX",
        signal_timestamp=datetime(2026, 5, 15, 8, 0, 0),
    )
    set_llm_context(ctx)
    result = get_llm_context()
    assert result.agent_name == "news_agent"
    assert result.ticker == "GOLD"
    assert result.signal_timestamp == datetime(2026, 5, 15, 8, 0, 0)


def test_set_and_get_pipeline_timestamp():
    from src.ai.llm_call_context import set_pipeline_timestamp, get_pipeline_timestamp
    ts = datetime(2026, 5, 15, 9, 30, 0)
    set_pipeline_timestamp(ts)
    assert get_pipeline_timestamp() == ts


def test_pipeline_timestamp_default_is_none():
    import threading
    result = []
    def _check():
        from src.ai.llm_call_context import get_pipeline_timestamp
        result.append(get_pipeline_timestamp())
    t = threading.Thread(target=_check)
    t.start(); t.join()
    assert result[0] is None


def test_pricing_openrouter_is_zero():
    from src.ai.token_pricing import PRICING
    assert PRICING["openrouter"]["input"] == 0.0
    assert PRICING["openrouter"]["output"] == 0.0


def test_pricing_gemini_is_nonzero():
    from src.ai.token_pricing import PRICING
    assert PRICING["gemini"]["input"] > 0
    assert PRICING["gemini"]["output"] > 0


def test_log_if_usage_writes_row(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    monkeypatch.setattr("src.ai.token_logger.SessionLocal", Session)

    from src.ai.llm_call_context import set_llm_context, LLMCallContext
    set_llm_context(LLMCallContext("decision_agent", "stock decision", ticker="INFY", asset_class="NSE"))

    fake_response = MagicMock()
    fake_response.usage_metadata = {"input_tokens": 300, "output_tokens": 120, "total_tokens": 420}
    fake_response.response_metadata = {}

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "gemini", "gemini-2.5-flash-lite")

    db = Session()
    row = db.query(TokenUsageLog).filter_by(ticker="INFY").first()
    assert row is not None
    assert row.prompt_tokens == 300
    assert row.completion_tokens == 120
    assert row.total_tokens == 420
    assert row.cost_usd > 0
    db.close()


def test_log_if_usage_falls_back_to_response_metadata(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base, TokenUsageLog

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr("src.ai.token_logger.SessionLocal", Session)

    from src.ai.llm_call_context import set_llm_context, LLMCallContext
    set_llm_context(LLMCallContext("technical_agent", "technical summary", ticker="WIPRO", asset_class="NSE"))

    fake_response = MagicMock()
    fake_response.usage_metadata = {}
    fake_response.response_metadata = {
        "token_usage": {"prompt_tokens": 150, "completion_tokens": 60, "total_tokens": 210}
    }

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "openrouter", "deepseek/deepseek-chat-v3-0324:free")

    db = Session()
    row = db.query(TokenUsageLog).filter_by(ticker="WIPRO").first()
    assert row is not None
    assert row.prompt_tokens == 150
    assert row.cost_usd == 0.0
    db.close()


def test_log_if_usage_never_raises_on_bad_response(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.data.database import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("src.ai.token_logger.SessionLocal", sessionmaker(bind=engine))

    fake_response = MagicMock()
    fake_response.usage_metadata = None
    fake_response.response_metadata = None

    from src.ai.token_logger import log_if_usage
    log_if_usage(fake_response, "gemini", "gemini-2.5-flash-lite")  # must not raise
