"""
LLM provider — routes calls through Gemini (primary) with OpenRouter fallback.

Gemini is the base model. OpenRouter (DeepSeek V3 free) stays wired as an
automatic safety net that engages only when GEMINI_API_KEY is exhausted/errors
*and* OPENROUTER_API_KEY is configured. Leave OPENROUTER_API_KEY unset to run
Gemini-only.

Each provider has its own token-bucket rate limiter; on any exception from
the primary, the call is retried against the fallback. If both fail, a
BrainRateLimitedError is raised so the orchestrator/scheduler circuit-breakers
trip exactly as before.
"""
import logging
import os
from typing import Optional

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_community.chat_models import ChatOpenAI

from src.brain.rate_limiter import (
    BrainRateLimitedError, RateLimitedLLM, TokenBucket,
)


load_dotenv()
logger = logging.getLogger(__name__)


GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_MODEL = os.getenv(
    "OPENROUTER_MODEL", "deepseek/deepseek-chat-v3-0324:free"
).strip()
OPENROUTER_BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
).strip()

OPENROUTER_RPM = int(os.getenv("OPENROUTER_RPM", "18"))
GEMINI_RPM = int(os.getenv("GEMINI_RPM", "25"))


# Per-provider buckets — independent so OpenRouter exhaustion doesn't gate
# Gemini fallback calls and vice versa.
_openrouter_bucket = TokenBucket(
    rate_per_minute=OPENROUTER_RPM, capacity=OPENROUTER_RPM,
)
_gemini_bucket = TokenBucket(
    rate_per_minute=GEMINI_RPM, capacity=GEMINI_RPM,
)


def _build_openrouter_llm(temperature: float):
    if not OPENROUTER_API_KEY:
        return None
    return ChatOpenAI(
        model=OPENROUTER_MODEL,
        openai_api_key=OPENROUTER_API_KEY,
        openai_api_base=OPENROUTER_BASE_URL,
        temperature=temperature,
    )


def _build_gemini_llm(model: str, temperature: float):
    if not GEMINI_API_KEY:
        return None
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=GEMINI_API_KEY,
        temperature=temperature,
        convert_system_message_to_human=True,
    )


class RoutedLLM:
    """
    Tries primary, falls back to secondary on any exception.

    Each provider call is gated by its own RateLimitedLLM (existing retry-on-429
    + bucket logic). The only exception type that escapes RoutedLLM is
    BrainRateLimitedError — preserving the contract that brain/orchestrator.py
    and scheduler/jobs.py rely on for circuit-breaking.
    """

    def __init__(
        self,
        primary,
        primary_bucket: TokenBucket,
        fallback,
        fallback_bucket: TokenBucket,
        max_retries: int = 3,
        primary_provider: str = "unknown",
        primary_model_id: str = "unknown",
        fallback_provider: str = "unknown",
        fallback_model_id: str = "unknown",
    ):
        self._primary = (
            RateLimitedLLM(
                primary, primary_bucket, max_retries=max_retries,
                provider=primary_provider, model_id=primary_model_id,
            )
            if primary is not None else None
        )
        self._fallback = (
            RateLimitedLLM(
                fallback, fallback_bucket, max_retries=max_retries,
                provider=fallback_provider, model_id=fallback_model_id,
            )
            if fallback is not None else None
        )
        self._primary_label = primary_provider
        self._fallback_label = fallback_provider

    def invoke(self, messages):
        primary_err: Optional[Exception] = None
        if self._primary is not None:
            try:
                return self._primary.invoke(messages)
            except Exception as e:
                primary_err = e
                logger.warning(
                    "[llm_provider] primary (%s) failed (%s); "
                    "falling back to %s", self._primary_label, e,
                    self._fallback_label,
                )
        if self._fallback is not None:
            try:
                return self._fallback.invoke(messages)
            except Exception as e:
                raise BrainRateLimitedError(
                    f"Both LLM providers failed. "
                    f"Primary: {primary_err}. Fallback: {e}"
                ) from e
        raise BrainRateLimitedError(
            f"No LLM provider available. Primary error: {primary_err}"
        )


def get_llm(model: str = "gemini-2.5-flash-lite", temperature: float = 0.3):
    """
    Returns a RoutedLLM that prefers Gemini and falls back to OpenRouter.

    The `model` parameter names the Gemini (primary) model — OpenRouter's
    fallback model id comes from OPENROUTER_MODEL env var. This preserves the
    existing call-site signature.
    """
    primary = _build_gemini_llm(model, temperature)
    fallback = _build_openrouter_llm(temperature)
    if primary is None and fallback is None:
        raise ValueError(
            "No LLM API key configured. Set GEMINI_API_KEY and/or "
            "OPENROUTER_API_KEY in .env"
        )
    return RoutedLLM(
        primary=primary, primary_bucket=_gemini_bucket,
        fallback=fallback, fallback_bucket=_openrouter_bucket,
        primary_provider="gemini", primary_model_id=model,
        fallback_provider="openrouter", fallback_model_id=OPENROUTER_MODEL,
    )


def get_llm_for_reasoning(temperature: float = 0.2):
    """Lower-temperature LLM for the Decision Agent's investment recs."""
    return get_llm(temperature=temperature)


def get_llm_for_summarization(temperature: float = 0.4):
    """Slightly-higher-temperature LLM for the News Agent's sentiment."""
    return get_llm(temperature=temperature)
