"""Tests that RateLimitedLLM logs token usage after a successful invoke."""
from unittest.mock import MagicMock, patch


def _make_fake_response(input_tokens: int, output_tokens: int):
    r = MagicMock()
    r.content = "BUY: RELIANCE"
    r.usage_metadata = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    r.response_metadata = {}
    return r


def test_rate_limited_llm_passes_provider_and_model_id_to_logger():
    from src.brain.rate_limiter import RateLimitedLLM, TokenBucket

    logged = []

    def _fake_log(response, provider, model_id):
        logged.append({"provider": provider, "model_id": model_id})

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = _make_fake_response(100, 40)

    rl = RateLimitedLLM(fake_llm, bucket, provider="gemini", model_id="gemini-2.5-flash-lite")

    with patch("src.brain.rate_limiter.log_if_usage", _fake_log):
        result = rl.invoke(["hello"])

    assert result.content == "BUY: RELIANCE"
    assert len(logged) == 1
    assert logged[0]["provider"] == "gemini"
    assert logged[0]["model_id"] == "gemini-2.5-flash-lite"


def test_rate_limited_llm_still_returns_response_on_logger_exception():
    from src.brain.rate_limiter import RateLimitedLLM, TokenBucket

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = _make_fake_response(50, 20)

    rl = RateLimitedLLM(fake_llm, bucket, provider="openrouter", model_id="deepseek")

    def _exploding_log(*a):
        raise RuntimeError("DB is down")

    with patch("src.brain.rate_limiter.log_if_usage", _exploding_log):
        result = rl.invoke(["hello"])  # must not raise

    assert result.content == "BUY: RELIANCE"


def test_routed_llm_passes_provider_ids_through():
    from src.ai.llm_provider import RoutedLLM
    from src.brain.rate_limiter import TokenBucket

    bucket = TokenBucket(rate_per_minute=600, capacity=10)
    fake_primary = MagicMock()
    fake_primary.invoke.return_value = _make_fake_response(100, 40)

    routed = RoutedLLM(
        primary=fake_primary, primary_bucket=bucket,
        fallback=None, fallback_bucket=bucket,
        primary_provider="openrouter", primary_model_id="deepseek/test",
        fallback_provider="gemini", fallback_model_id="gemini-test",
    )

    assert routed._primary._provider == "openrouter"
    assert routed._primary._model_id == "deepseek/test"
