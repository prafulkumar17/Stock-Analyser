"""Shared brain utilities."""
import re


def strip_markdown_fences(text: str) -> str:
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text.strip(), re.DOTALL)
    return fence.group(1) if fence else text
