"""
LLM provider pricing per token (USD).

Update these rates if provider pricing changes.
Gemini 2.5 Flash Lite rates as of 2026-05: $0.10/1M input, $0.40/1M output.
OpenRouter DeepSeek free tier: $0.
"""

PRICING: dict[str, dict[str, float]] = {
    "openrouter": {
        "input": 0.0,
        "output": 0.0,
    },
    "gemini": {
        "input": 0.10 / 1_000_000,
        "output": 0.40 / 1_000_000,
    },
}
