"""Tests for the OpenRouter -> Gemini RoutedLLM wrapper."""
import pytest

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
