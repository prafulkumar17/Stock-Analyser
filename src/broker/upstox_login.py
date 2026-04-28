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

import httpx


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


def _base_url() -> str:
    return os.environ.get("UPSTOX_BASE_URL", "https://api.upstox.com")


def exchange_code_for_token(
    code: str, client_id: str, client_secret: str, redirect_uri: str,
) -> Optional[str]:
    """
    POST /v2/login/authorization/token with the auth code from the OAuth
    redirect; return the access_token string or None on any failure.
    """
    try:
        resp = httpx.post(
            f"{_base_url()}/v2/login/authorization/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            headers={"Accept": "application/json"},
            timeout=15.0,
        )
        if resp.status_code != 200:
            print(f"[upstox_login] token exchange failed: status={resp.status_code} body={resp.text[:300]}",
                  file=sys.stderr)
            return None
        token = resp.json().get("data", {}).get("access_token")
        if not token:
            print(f"[upstox_login] token exchange OK but no access_token in response: {resp.text[:300]}",
                  file=sys.stderr)
            return None
        return token
    except Exception as e:
        print(f"[upstox_login] token exchange error: {e}", file=sys.stderr)
        return None
