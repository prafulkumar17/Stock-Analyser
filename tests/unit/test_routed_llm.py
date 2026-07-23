"""Tests for the OpenRouter -> Gemini RoutedLLM wrapper."""
import pytest

import src.ai.llm_provider as provider
from src.ai.llm_provider import RoutedLLM
from src.brain.rate_limiter import TokenBucket, BrainRateLimitedError


class _FakeLLM:
    """Minimal fake LangChain chat model: scripted invoke result or exception."""

    def __init__(self, response=None, raises: Exception | None = None):
        self.response = response
        self.raises = raises
        self.invoke_calls = 0

    def invoke(self, messages):
        self.invoke_calls += 1
        if self.raises is not None:
            raise self.raises
        return self.response


def _bucket() -> TokenBucket:
    # Generous bucket so wait_and_consume never blocks the tests.
    return TokenBucket(rate_per_minute=600, capacity=600)


def test_primary_succeeds_fallback_not_called():
    primary = _FakeLLM(response="primary-msg")
    fallback = _FakeLLM(raises=AssertionError("fallback should not be called"))

    routed = RoutedLLM(
        primary=primary, primary_bucket=_bucket(),
        fallback=fallback, fallback_bucket=_bucket(),
    )

    assert routed.invoke([]) == "primary-msg"
    assert primary.invoke_calls == 1
    assert fallback.invoke_calls == 0


def test_primary_raises_fallback_returns():
    primary = _FakeLLM(raises=Exception("openrouter boom"))
    fallback = _FakeLLM(response="gemini-msg")

    routed = RoutedLLM(
        primary=primary, primary_bucket=_bucket(),
        fallback=fallback, fallback_bucket=_bucket(),
    )

    assert routed.invoke([]) == "gemini-msg"
    assert primary.invoke_calls == 1
    assert fallback.invoke_calls == 1


def test_both_fail_raises_brain_rate_limited():
    primary = _FakeLLM(raises=Exception("openrouter boom"))
    fallback = _FakeLLM(raises=Exception("gemini boom"))

    routed = RoutedLLM(
        primary=primary, primary_bucket=_bucket(),
        fallback=fallback, fallback_bucket=_bucket(),
    )

    with pytest.raises(BrainRateLimitedError):
        routed.invoke([])


def test_missing_primary_uses_fallback_only():
    fallback = _FakeLLM(response="gemini-msg")

    routed = RoutedLLM(
        primary=None, primary_bucket=_bucket(),
        fallback=fallback, fallback_bucket=_bucket(),
    )

    assert routed.invoke([]) == "gemini-msg"
    assert fallback.invoke_calls == 1


def test_missing_both_raises_brain_rate_limited():
    routed = RoutedLLM(
        primary=None, primary_bucket=_bucket(),
        fallback=None, fallback_bucket=_bucket(),
    )

    with pytest.raises(BrainRateLimitedError):
        routed.invoke([])


# --- Tier-B model routing -----------------------------------------------------
# Each role-getter must request the Gemini model configured for its tier, so the
# premium deciders (reasoning) can run a stronger model than the cheap agents.

def _capture_gemini_model(monkeypatch):
    """Stub the Gemini/OpenRouter builders and capture the model id requested."""
    captured = {}

    def fake_build_gemini(model, temperature):
        captured["model"] = model
        captured["temperature"] = temperature
        return _FakeLLM(response="ok")

    monkeypatch.setattr(provider, "_build_gemini_llm", fake_build_gemini)
    monkeypatch.setattr(provider, "_build_openrouter_llm", lambda temperature: None)
    return captured


def test_default_getter_uses_default_model(monkeypatch):
    captured = _capture_gemini_model(monkeypatch)
    monkeypatch.setattr(provider, "MODEL_DEFAULT", "gemini-2.5-flash-lite")
    provider.get_llm()
    assert captured["model"] == "gemini-2.5-flash-lite"


def test_reasoning_getter_uses_premium_model(monkeypatch):
    captured = _capture_gemini_model(monkeypatch)
    monkeypatch.setattr(provider, "MODEL_REASONING", "gemini-3.5-flash-lite")
    provider.get_llm_for_reasoning()
    assert captured["model"] == "gemini-3.5-flash-lite"


def test_summarization_getter_uses_cheap_model(monkeypatch):
    captured = _capture_gemini_model(monkeypatch)
    monkeypatch.setattr(provider, "MODEL_SUMMARIZATION", "gemini-2.5-flash-lite")
    provider.get_llm_for_summarization()
    assert captured["model"] == "gemini-2.5-flash-lite"


def test_explicit_model_arg_overrides_default(monkeypatch):
    captured = _capture_gemini_model(monkeypatch)
    provider.get_llm(model="gemini-custom-xyz")
    assert captured["model"] == "gemini-custom-xyz"


def test_tier_b_defaults(monkeypatch):
    """Out of the box, reasoning is premium (3.5) and the rest are cheap (2.5)."""
    assert provider.MODEL_REASONING == "gemini-3.5-flash-lite"
    assert provider.MODEL_DEFAULT == "gemini-2.5-flash-lite"
    assert provider.MODEL_SUMMARIZATION == "gemini-2.5-flash-lite"


# --- Content normalization (Gemini 3.x returns list-of-parts, 2.5 a string) ---

def test_content_to_text_passthrough_string():
    assert provider._content_to_text("hello") == "hello"


def test_content_to_text_flattens_gemini3_parts():
    # Shape returned by gemini-3.5-flash-lite via langchain_google_genai.
    content = [{"type": "text", "text": "OK", "extras": {"signature": "abc"}}]
    assert provider._content_to_text(content) == "OK"


def test_content_to_text_joins_multiple_parts():
    content = [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]
    assert provider._content_to_text(content) == "ab"


class _Msg:
    """Minimal stand-in for an AIMessage with a mutable .content."""
    def __init__(self, content):
        self.content = content


def test_routed_llm_normalizes_list_content_to_string():
    """A 3.x-style list content must be flattened to a string for callers."""
    primary = _FakeLLM(response=_Msg([{"type": "text", "text": "JSON-HERE"}]))
    routed = RoutedLLM(
        primary=primary, primary_bucket=_bucket(),
        fallback=None, fallback_bucket=_bucket(),
    )
    out = routed.invoke([])
    assert out.content == "JSON-HERE"


def test_routed_llm_leaves_string_content_untouched():
    primary = _FakeLLM(response=_Msg("already a string"))
    routed = RoutedLLM(
        primary=primary, primary_bucket=_bucket(),
        fallback=None, fallback_bucket=_bucket(),
    )
    assert routed.invoke([]).content == "already a string"
