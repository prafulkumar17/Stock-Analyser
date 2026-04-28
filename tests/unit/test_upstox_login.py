"""Tests for the Upstox OAuth login CLI helper."""
from pathlib import Path

import pytest


def _write_env(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def test_rewrite_env_replaces_existing_token(tmp_path: Path):
    from src.broker.upstox_login import rewrite_env_token
    env = tmp_path / ".env"
    _write_env(env, (
        "GEMINI_API_KEY=secret-key\n"
        "UPSTOX_API_KEY=app-key\n"
        "UPSTOX_ACCESS_TOKEN=old-token\n"
        "EMAIL_RECIPIENT=foo@bar.com\n"
    ))
    rewrite_env_token(env, "fresh-token-xyz")
    out = env.read_text(encoding="utf-8")
    assert "UPSTOX_ACCESS_TOKEN=fresh-token-xyz" in out
    assert "old-token" not in out
    # Other keys must be preserved verbatim, in original order
    lines = out.splitlines()
    assert lines[0] == "GEMINI_API_KEY=secret-key"
    assert lines[1] == "UPSTOX_API_KEY=app-key"
    assert lines[3] == "EMAIL_RECIPIENT=foo@bar.com"


def test_rewrite_env_appends_when_key_missing(tmp_path: Path):
    from src.broker.upstox_login import rewrite_env_token
    env = tmp_path / ".env"
    _write_env(env, "GEMINI_API_KEY=secret-key\n")
    rewrite_env_token(env, "fresh-token-xyz")
    out = env.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=secret-key" in out
    assert "UPSTOX_ACCESS_TOKEN=fresh-token-xyz" in out


def test_rewrite_env_handles_empty_existing_value(tmp_path: Path):
    from src.broker.upstox_login import rewrite_env_token
    env = tmp_path / ".env"
    _write_env(env, "UPSTOX_ACCESS_TOKEN=\n")
    rewrite_env_token(env, "new-token")
    out = env.read_text(encoding="utf-8")
    assert "UPSTOX_ACCESS_TOKEN=new-token" in out
    # Should not duplicate the line
    assert out.count("UPSTOX_ACCESS_TOKEN=") == 1


def test_rewrite_env_preserves_inline_comment_lines(tmp_path: Path):
    """Comments before/after the token line are preserved unchanged."""
    from src.broker.upstox_login import rewrite_env_token
    env = tmp_path / ".env"
    _write_env(env, (
        "# Upstox broker\n"
        "UPSTOX_ACCESS_TOKEN=oldval\n"
        "# Other config\n"
        "FOO=bar\n"
    ))
    rewrite_env_token(env, "newval")
    out = env.read_text(encoding="utf-8")
    lines = out.splitlines()
    assert lines[0] == "# Upstox broker"
    assert lines[1] == "UPSTOX_ACCESS_TOKEN=newval"
    assert lines[2] == "# Other config"
    assert lines[3] == "FOO=bar"


import httpx
import respx


def test_exchange_code_for_token_success():
    from src.broker.upstox_login import exchange_code_for_token
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            return_value=httpx.Response(200, json={
                "status": "success",
                "data": {"access_token": "the-new-token", "user_id": "abc"},
            })
        )
        token = exchange_code_for_token(
            code="auth-code-123",
            client_id="my-app-key",
            client_secret="my-app-secret",
            redirect_uri="http://localhost:5000/callback",
        )
    assert token == "the-new-token"


def test_exchange_code_for_token_returns_none_on_4xx():
    from src.broker.upstox_login import exchange_code_for_token
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            return_value=httpx.Response(400, json={"error": "invalid_grant"})
        )
        token = exchange_code_for_token(
            code="bad-code",
            client_id="my-app-key",
            client_secret="my-app-secret",
            redirect_uri="http://localhost:5000/callback",
        )
    assert token is None


def test_exchange_code_for_token_returns_none_when_token_missing():
    from src.broker.upstox_login import exchange_code_for_token
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            return_value=httpx.Response(200, json={"status": "success", "data": {}})
        )
        token = exchange_code_for_token(
            code="weird-code",
            client_id="my-app-key",
            client_secret="my-app-secret",
            redirect_uri="http://localhost:5000/callback",
        )
    assert token is None


from unittest.mock import patch


def test_run_login_orchestrates_oauth_dance(tmp_path: Path, monkeypatch):
    """
    The full run_login() pipeline: builds auth URL, opens browser, captures
    code from local server, exchanges it, writes .env. We mock browser open
    + the local server (returns code directly) + the HTTP token exchange.
    """
    from src.broker import upstox_login

    env = tmp_path / ".env"
    env.write_text(
        "UPSTOX_API_KEY=app-key\n"
        "UPSTOX_API_SECRET=app-secret\n"
        "UPSTOX_REDIRECT_URI=http://localhost:5000/callback\n"
        "UPSTOX_ACCESS_TOKEN=stale\n",
        encoding="utf-8",
    )

    opened_urls = []
    def fake_open(url): opened_urls.append(url)

    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            return_value=httpx.Response(200, json={
                "status": "success",
                "data": {"access_token": "fresh-token"},
            })
        )
        with patch.object(upstox_login, "_open_browser", fake_open), \
             patch.object(upstox_login, "_wait_for_callback_code",
                          return_value="captured-code"):
            rc = upstox_login.run_login(env_path=env)

    assert rc == 0
    assert env.read_text(encoding="utf-8").count("UPSTOX_ACCESS_TOKEN=fresh-token") == 1
    assert "stale" not in env.read_text(encoding="utf-8")
    # Auth URL was opened with the right query params
    assert len(opened_urls) == 1
    assert "client_id=app-key" in opened_urls[0]
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A5000%2Fcallback" in opened_urls[0]


def test_run_login_returns_nonzero_when_secrets_missing(tmp_path: Path):
    from src.broker.upstox_login import run_login
    env = tmp_path / ".env"
    env.write_text("FOO=bar\n", encoding="utf-8")  # no UPSTOX_API_KEY etc.
    rc = run_login(env_path=env)
    assert rc != 0


def test_run_login_returns_nonzero_when_token_exchange_fails(tmp_path: Path, monkeypatch):
    from src.broker import upstox_login
    env = tmp_path / ".env"
    env.write_text(
        "UPSTOX_API_KEY=app-key\n"
        "UPSTOX_API_SECRET=app-secret\n"
        "UPSTOX_REDIRECT_URI=http://localhost:5000/callback\n",
        encoding="utf-8",
    )
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            return_value=httpx.Response(400, json={"error": "invalid_grant"})
        )
        with patch.object(upstox_login, "_open_browser", lambda u: None), \
             patch.object(upstox_login, "_wait_for_callback_code",
                          return_value="captured-code"):
            rc = upstox_login.run_login(env_path=env)
    assert rc != 0


def test_exchange_code_for_token_returns_none_on_network_error():
    from src.broker.upstox_login import exchange_code_for_token
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.post("/v2/login/authorization/token").mock(
            side_effect=httpx.ConnectError("boom")
        )
        token = exchange_code_for_token(
            code="auth-code-123",
            client_id="my-app-key",
            client_secret="my-app-secret",
            redirect_uri="http://localhost:5000/callback",
        )
    assert token is None
