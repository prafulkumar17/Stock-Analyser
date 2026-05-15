"""
Token-bucket rate limiter for LLM calls.

Provides the primitives (TokenBucket, RateLimitedLLM, BrainRateLimitedError);
provider-specific buckets live in src/ai/llm_provider.py.
"""
import time
import threading

# Module-level import so tests can patch 'src.brain.rate_limiter.log_if_usage'.
# Use a try/except so the module still loads in minimal test environments that
# lack the full DB stack.
try:
    from src.ai.token_logger import log_if_usage
except Exception:  # noqa: BLE001
    def log_if_usage(response, provider, model_id):  # type: ignore[misc]
        pass


class BrainRateLimitedError(RuntimeError):
    """Raised when the LLM provider rate-limits us past our retry budget.

    Distinct from plain RuntimeError so callers (notably news_poll_job) can
    detect persistent rate-limiting and trip a circuit-breaker instead of
    grinding through every article in series.
    """


class TokenBucket:
    """Thread-safe token bucket. Refills at `rate_per_minute` up to `capacity`."""

    def __init__(self, rate_per_minute: float, capacity: int):
        self.rate_per_second = rate_per_minute / 60.0
        self.capacity = capacity
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_second)
        self.last_refill = now

    def try_consume(self, n: int = 1) -> bool:
        with self._lock:
            self._refill()
            if self.tokens >= n:
                self.tokens -= n
                return True
            return False

    def wait_and_consume(self, n: int = 1, timeout: float = 30.0) -> bool:
        """Block until tokens are available or timeout elapses."""
        deadline = time.monotonic() + timeout
        while True:
            if self.try_consume(n):
                return True
            if time.monotonic() >= deadline:
                return False
            with self._lock:
                missing = n - self.tokens
                wait = max(0.05, missing / self.rate_per_second)
            time.sleep(min(wait, 0.5))


class RateLimitedLLM:
    """
    Wraps an LLM with a token bucket. Waits for a token before each call,
    with exponential backoff on 429 errors.

    provider and model_id are metadata-only — they are passed to the token
    logger after each successful invoke and do not affect the LLM call itself.
    """
    def __init__(
        self,
        llm,
        bucket: TokenBucket,
        max_retries: int = 3,
        provider: str = "unknown",
        model_id: str = "unknown",
    ):
        self.llm = llm
        self.bucket = bucket
        self.max_retries = max_retries
        self._provider = provider
        self._model_id = model_id

    def invoke(self, messages):
        backoff = 1.0
        for attempt in range(self.max_retries):
            self.bucket.wait_and_consume(timeout=60.0)
            try:
                response = self.llm.invoke(messages)
                try:
                    log_if_usage(response, self._provider, self._model_id)
                except Exception:  # noqa: BLE001
                    pass  # logging failure must never break the LLM call
                return response
            except Exception as e:
                msg = str(e).lower()
                if "429" in msg or "quota" in msg or "rate" in msg:
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                raise
        raise BrainRateLimitedError(
            f"LLM call failed after {self.max_retries} retries (likely rate-limited)"
        )
