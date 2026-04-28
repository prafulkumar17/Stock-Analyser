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
