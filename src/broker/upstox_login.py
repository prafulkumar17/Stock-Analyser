"""
Upstox OAuth login CLI.

Run daily via:  python -m src.broker.upstox_login

Reads UPSTOX_API_KEY / UPSTOX_API_SECRET / UPSTOX_REDIRECT_URI from .env,
runs the OAuth dance (open browser, capture redirect on localhost),
exchanges the auth code for an access_token, and writes it back to .env.
"""
import os
import re
import sys
from pathlib import Path
from typing import Optional


def rewrite_env_token(env_path: Path, new_token: str) -> None:
    """
    Replace the value of UPSTOX_ACCESS_TOKEN in `env_path` with `new_token`.
    If the key is absent, append it. Other lines and their order are preserved.
    Atomic write via temp file + os.replace.
    """
    text = env_path.read_text(encoding="utf-8")
    pattern = re.compile(r"^UPSTOX_ACCESS_TOKEN=.*$", re.MULTILINE)
    if pattern.search(text):
        new_text = pattern.sub(f"UPSTOX_ACCESS_TOKEN={new_token}", text)
    else:
        # Append on a new line (with trailing newline)
        suffix = "" if text.endswith("\n") else "\n"
        new_text = f"{text}{suffix}UPSTOX_ACCESS_TOKEN={new_token}\n"
    tmp = env_path.with_suffix(env_path.suffix + ".tmp")
    tmp.write_text(new_text, encoding="utf-8")
    os.replace(tmp, env_path)
