"""
Upstox OAuth login CLI.

Run daily via:  python -m src.broker.upstox_login

Reads UPSTOX_API_KEY / UPSTOX_API_SECRET / UPSTOX_REDIRECT_URI from .env,
runs the OAuth dance (open browser, capture redirect on localhost),
exchanges the auth code for an access_token, and writes it back to .env.
"""
import http.server
import os
import re
import sys
import urllib.parse
import webbrowser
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


def _safe_error_summary(resp: httpx.Response) -> str:
    """
    Build a stderr-safe one-line summary of a token-endpoint response.
    Parses JSON and emits only allowlisted error fields — never the raw body,
    which could contain an access_token if Upstox's response shape changes.
    """
    try:
        body = resp.json()
        if not isinstance(body, dict):
            return f"non-dict body (type={type(body).__name__})"
        errors = body.get("errors") or []
        if errors and isinstance(errors, list) and isinstance(errors[0], dict):
            err = errors[0]
            return (f"errorCode={err.get('errorCode')!r} "
                    f"message={err.get('message')!r}")
        return f"status={body.get('status')!r}"
    except Exception:
        # Body wasn't JSON. Don't print it — could be HTML with anything.
        return f"non-JSON body (len={len(resp.content)})"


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
            print(
                f"[upstox_login] token exchange failed: status={resp.status_code} "
                f"{_safe_error_summary(resp)}",
                file=sys.stderr,
            )
            return None
        body = resp.json()
        # Upstox v2 has returned tokens both wrapped (`data.access_token`) and
        # flat (`access_token` at top level) across versions. Try both.
        token = (
            (body.get("data") or {}).get("access_token")
            or body.get("access_token")
        )
        if not token:
            print(
                f"[upstox_login] token exchange OK but no access_token in response: "
                f"keys={list(body.keys()) if isinstance(body, dict) else type(body).__name__} "
                f"{_safe_error_summary(resp)}",
                file=sys.stderr,
            )
            return None
        return token
    except Exception as e:
        print(f"[upstox_login] token exchange error: {e}", file=sys.stderr)
        return None


def _read_env(env_path: Path) -> dict:
    """Parse a .env into a {key: value} dict. Comment lines are skipped."""
    out: dict = {}
    if not env_path.exists():
        return out
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        # Strip inline comment after value (preceded by whitespace)
        if "#" in v:
            v = v.split("#", 1)[0]
        out[k.strip()] = v.strip()
    return out


def _open_browser(url: str) -> None:
    webbrowser.open(url)


def _wait_for_callback_code(redirect_uri: str, timeout_sec: int = 120) -> Optional[str]:
    """
    Spin up a one-shot HTTPServer on the host:port from `redirect_uri`,
    wait for one GET to its path, and return the `code` query param.
    Returns None on timeout or missing code.
    """
    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 5000
    path = parsed.path or "/callback"

    captured: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            req = urllib.parse.urlparse(self.path)
            if req.path != path:
                self.send_response(404); self.end_headers(); return
            qs = urllib.parse.parse_qs(req.query)
            code = qs.get("code", [None])[0]
            captured["code"] = code
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            body = b"<html><body><h1>Login complete</h1><p>You can close this window.</p></body></html>"
            self.wfile.write(body)
        def log_message(self, *args, **kwargs):
            pass  # silence stdlib's noisy default

    server = http.server.HTTPServer((host, port), Handler)
    server.timeout = timeout_sec
    # Handle exactly one request, then shut down
    server.handle_request()
    server.server_close()
    return captured.get("code")


def run_login(env_path: Path = Path(".env")) -> int:
    """
    Full OAuth dance. Returns 0 on success, non-zero on failure.
    Side effect: rewrites UPSTOX_ACCESS_TOKEN line in env_path.
    """
    cfg = _read_env(env_path)
    api_key = cfg.get("UPSTOX_API_KEY")
    api_secret = cfg.get("UPSTOX_API_SECRET")
    redirect_uri = cfg.get("UPSTOX_REDIRECT_URI", "http://localhost:5000/callback")
    if not api_key or not api_secret:
        print("[upstox_login] UPSTOX_API_KEY / UPSTOX_API_SECRET missing in .env",
              file=sys.stderr)
        return 1

    auth_url = (
        f"{_base_url()}/v2/login/authorization/dialog"
        f"?client_id={urllib.parse.quote(api_key)}"
        f"&redirect_uri={urllib.parse.quote(redirect_uri, safe='')}"
        f"&response_type=code"
    )
    print(f"[upstox_login] opening browser: {auth_url}")
    _open_browser(auth_url)

    print(f"[upstox_login] waiting for callback at {redirect_uri} (120s timeout)...")
    code = _wait_for_callback_code(redirect_uri)
    if not code:
        print("[upstox_login] no auth code received (timeout or denied)",
              file=sys.stderr)
        return 2

    token = exchange_code_for_token(code, api_key, api_secret, redirect_uri)
    if not token:
        print("[upstox_login] token exchange failed (see error above)",
              file=sys.stderr)
        return 3

    rewrite_env_token(env_path, token)
    print("[upstox_login] success — UPSTOX_ACCESS_TOKEN updated in .env")
    return 0


if __name__ == "__main__":
    sys.exit(run_login())
