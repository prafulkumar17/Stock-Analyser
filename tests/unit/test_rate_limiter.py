"""Tests for the token-bucket rate limiter."""
import time
from src.brain.rate_limiter import TokenBucket, RateLimitedLLM


def test_token_bucket_allows_burst_up_to_capacity():
    bucket = TokenBucket(rate_per_minute=12, capacity=12)
    for _ in range(12):
        assert bucket.try_consume() is True
    # 13th in same instant should fail (no time passed → no refill)
    assert bucket.try_consume() is False


def test_token_bucket_refills_over_time():
    # 60 RPM = 1 token per second
    bucket = TokenBucket(rate_per_minute=60, capacity=1)
    assert bucket.try_consume() is True
    assert bucket.try_consume() is False
    time.sleep(1.1)
    assert bucket.try_consume() is True


def test_rate_limited_llm_blocks_until_available(monkeypatch):
    """The wait_and_consume() helper should sleep until a token is free."""
    bucket = TokenBucket(rate_per_minute=120, capacity=1)
    bucket.try_consume()  # drain
    start = time.monotonic()
    bucket.wait_and_consume(timeout=2.0)
    elapsed = time.monotonic() - start
    assert 0.4 < elapsed < 0.7  # ~0.5s for 120 RPM refill
