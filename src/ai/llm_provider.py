"""
LLM Provider — configures and provides LLM instances for agents.
Primary: Google Gemini (gemini-2.5-flash-lite) | Fallback: Groq (DeepSeek)
Note: gemini-2.5-flash free tier is only 20 RPD; the brain runs many calls per
article so we default to flash-lite which has ~1500 RPD on free tier.
"""
import os
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")


def get_llm(model: str = "gemini-2.5-flash-lite", temperature: float = 0.3):
    """
    Returns the primary LLM instance (Gemini).
    Falls back to Groq/DeepSeek if Gemini key is not available.

    Args:
        model: Model name to use
        temperature: Sampling temperature

    Returns:
        LangChain ChatModel instance
    """
    if GEMINI_API_KEY:
        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=GEMINI_API_KEY,
            temperature=temperature,
            convert_system_message_to_human=True,
        )

    if GROQ_API_KEY:
        # Fallback to Groq (DeepSeek or other models)
        try:
            from langchain_community.chat_models import ChatOpenAI

            return ChatOpenAI(
                model="deepseek-r1-distill-llama-70b",
                openai_api_key=GROQ_API_KEY,
                openai_api_base="https://api.groq.com/openai/v1",
                temperature=temperature,
            )
        except ImportError:
            pass

    raise ValueError(
        "No LLM API key configured. Set GEMINI_API_KEY or GROQ_API_KEY in .env"
    )


def get_llm_for_reasoning(temperature: float = 0.2):
    """
    Returns an LLM configured for deeper reasoning tasks (lower temperature).
    Used by the Decision Agent for investment recommendations.
    """
    return get_llm(temperature=temperature)


def get_llm_for_summarization(temperature: float = 0.4):
    """
    Returns an LLM configured for summarization tasks (slightly higher temperature).
    Used by the News Agent for sentiment analysis and headline summarization.
    """
    return get_llm(temperature=temperature)
