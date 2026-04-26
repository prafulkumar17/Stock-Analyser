"""Smoke test that conftest fixtures actually work."""
from langchain_core.messages import HumanMessage


def test_fake_llm_scripted_response(fake_llm):
    fake_llm.script("hello", "world")
    result = fake_llm.invoke([HumanMessage(content="say hello please")])
    assert result.content == "world"


def test_fake_llm_unscripted_raises(fake_llm):
    import pytest
    with pytest.raises(AssertionError, match="no script"):
        fake_llm.invoke([HumanMessage(content="unscripted")])


def test_in_memory_db_works(in_memory_db):
    from sqlalchemy import text
    result = in_memory_db.execute(text("SELECT 1")).scalar()
    assert result == 1
