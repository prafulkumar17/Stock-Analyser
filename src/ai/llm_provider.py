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


# Per-role model tiering (env-configurable). Tier B default: the trade-deciding
# calls (ripple expansion, decision, reverse trigger) run a stronger "reasoning"
# model, while narrative/sentiment agents stay on the cheap model. Flip any tier
# via env without code changes, e.g. GEMINI_MODEL_REASONING=gemini-3.5-flash to
# A/B a bigger model on the deciders.
MODEL_DEFAULT = os.getenv("GEMINI_MODEL_DEFAULT", "gemini-2.5-flash-lite").strip()
MODEL_REASONING = os.getenv("GEMINI_MODEL_REASONING", "gemini-3.5-flash-lite").strip()
MODEL_SUMMARIZATION = os.getenv(
    "GEMINI_MODEL_SUMMARIZATION", "gemini-2.5-flash-lite"
).strip()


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


def _content_to_text(content) -> str:
    """
    Normalize an LLM message's `content` to a plain string.

    Gemini 2.5 returns `content` as a str, but Gemini 3.x returns a list of
    content-part dicts (e.g. [{'type': 'text', 'text': '...', 'extras': {...}}]).
    Every caller parses a string (json.loads, regex, .strip()), so flatten list
    content to its concatenated text parts. Non-text parts are ignored.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text")
                if text is not None:
                    parts.append(text)
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return str(content)


def _normalize_message(result):
    """Coerce a chat-message result's `.content` to a string, in place.

    Leaves non-message results (e.g. bare strings in tests) untouched.
    """
    content = getattr(result, "content", None)
    if content is not None and not isinstance(content, str):
        try:
            result.content = _content_to_text(content)
        except Exception:  # pragma: no cover - defensive; never fail the call
            pass
    return result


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
                return _normalize_message(self._primary.invoke(messages))
            except Exception as e:
                primary_err = e
                logger.warning(
                    "[llm_provider] primary (%s) failed (%s); "
                    "falling back to %s", self._primary_label, e,
                    self._fallback_label,
                )
        if self._fallback is not None:
            try:
                return _normalize_message(self._fallback.invoke(messages))
            except Exception as e:
                raise BrainRateLimitedError(
                    f"Both LLM providers failed. "
                    f"Primary: {primary_err}. Fallback: {e}"
                ) from e
        raise BrainRateLimitedError(
            f"No LLM provider available. Primary error: {primary_err}"
        )


def get_llm(model: Optional[str] = None, temperature: float = 0.3):
    """
    Returns a RoutedLLM that prefers Gemini and falls back to OpenRouter.

    The `model` parameter names the Gemini (primary) model; when omitted it
    defaults to MODEL_DEFAULT (the cheap tier). OpenRouter's fallback model id
    comes from OPENROUTER_MODEL env var. This preserves the existing call-site
    signature (callers may still pass an explicit model).
    """
    model = model or MODEL_DEFAULT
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
    """
    Premium-tier LLM for the trade-deciding calls — ripple expansion, the
    BUY/SELL decision (equity + MCX), and the reverse trigger. Model comes from
    MODEL_REASONING (default gemini-3.5-flash-lite). Lower temperature for
    steadier judgement.
    """
    return get_llm(model=MODEL_REASONING, temperature=temperature)


def get_llm_for_summarization(temperature: float = 0.4):
    """
    Cheap-tier LLM for narrative/sentiment agents (news sentiment, etc.). Model
    comes from MODEL_SUMMARIZATION (default gemini-2.5-flash-lite). Slightly
    higher temperature for readable prose.
    """
    return get_llm(model=MODEL_SUMMARIZATION, temperature=temperature)
