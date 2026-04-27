# Broker Integration (Upstox) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the broken NSE chain fetcher with Upstox-backed implementation so Phase 4b-i can run on real market data, and unblock Phase 4b-iii (MCX commodity options).

**Architecture:** Three modules. (1) `src/broker/upstox_client.py` is a thin REST client that authenticates with `UPSTOX_ACCESS_TOKEN` from env and exposes `get_chain_for_expiry`, `get_spot`, `get_expiries`. (2) `src/broker/upstox_login.py` is a CLI run daily to refresh the rotating access token via Upstox OAuth. (3) `src/options/chain_fetcher.py` keeps its existing public interface (`get_underlying_spot`, `get_available_expiries`, `get_option_premium`) but its internals are replaced — it maps `NIFTY`/`BANKNIFTY` to Upstox instrument keys, owns the per-day cache, and delegates fetches to `upstox_client`. No changes required in any caller.

**Tech Stack:** Python 3.11+, httpx (already in repo), respx for HTTP mocking in tests, pytest.

**Spec:** `docs/superpowers/specs/2026-04-27-broker-integration-design.md`

---

## File Structure

**New files:**
- `src/broker/__init__.py` — empty package marker
- `src/broker/upstox_client.py` — REST client (~120 LOC)
- `src/broker/upstox_login.py` — OAuth CLI helper (~140 LOC)
- `tests/unit/test_upstox_client.py`
- `tests/unit/test_upstox_login.py`
- `docs/setup-upstox.md` — one-time setup instructions

**Modified files:**
- `src/options/chain_fetcher.py` — full rewrite of internals, public API unchanged
- `tests/unit/test_chain_fetcher.py` — re-target mocks from NSE to Upstox
- `.env` — add four new keys (handled by user; we update `.env.example` only)

**Files NOT touched (verifying public interface is preserved):**
- `src/options/translation_job.py`, `src/options/proactive_job.py`, `src/options/strike_picker.py`, `src/notifier/jobs.py` — all call `chain_fetcher` through its public functions.

---

## Task 1: Create `upstox_client.get_chain_for_expiry` with full failure handling

**Files:**
- Create: `src/broker/__init__.py`
- Create: `src/broker/upstox_client.py`
- Create: `tests/unit/test_upstox_client.py`

- [ ] **Step 1: Create empty package marker**

```python
# src/broker/__init__.py
```

(Empty file. Just creates the package.)

- [ ] **Step 2: Write the failing happy-path test**

Create `tests/unit/test_upstox_client.py`:

```python
"""Tests for the Upstox broker REST client."""
import os
from datetime import date
from unittest.mock import patch

import httpx
import pytest
import respx


# Used by every test to ensure a non-empty token is present
@pytest.fixture(autouse=True)
def _set_token(monkeypatch):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token-123")
    monkeypatch.setenv("UPSTOX_BASE_URL", "https://api.upstox.com")


def _fake_chain_response(strikes=None, expiry="2026-04-30"):
    """Build an Upstox /v2/option/chain response."""
    strikes = strikes or [
        {"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0},
        {"strike": 24550.0, "ce_ltp": 30.0, "pe_ltp": 80.0},
    ]
    return {
        "status": "success",
        "data": [
            {
                "expiry": expiry,
                "strike_price": s["strike"],
                "underlying_spot_price": 24500.0,
                "call_options": {"market_data": {"ltp": s["ce_ltp"]}},
                "put_options":  {"market_data": {"ltp": s["pe_ltp"]}},
            }
            for s in strikes
        ],
    }


def test_get_chain_for_expiry_happy_path():
    from src.broker.upstox_client import get_chain_for_expiry
    fixture = _fake_chain_response()
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is not None
    assert result["status"] == "success"
    assert len(result["data"]) == 2
    assert result["data"][0]["strike_price"] == 24500.0
```

- [ ] **Step 3: Run the test, confirm it fails**

```bash
pytest tests/unit/test_upstox_client.py::test_get_chain_for_expiry_happy_path -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'src.broker.upstox_client'`

- [ ] **Step 4: Write minimal implementation**

Create `src/broker/upstox_client.py`:

```python
"""
Upstox broker REST client.

Reads UPSTOX_ACCESS_TOKEN from env on each call (so a refresh during a
running process is picked up without restart). All endpoints return
parsed JSON dict / float / list-of-date on success, or None / [] on
any failure (HTTP non-2xx, network error, malformed JSON, missing token).
Never raises.
"""
import logging
import os
from datetime import date, datetime
from typing import Optional

import httpx


logger = logging.getLogger(__name__)


def _base_url() -> str:
    return os.environ.get("UPSTOX_BASE_URL", "https://api.upstox.com")


def _headers() -> Optional[dict]:
    token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if not token:
        logger.warning("[upstox_client] no access token — run upstox_login")
        return None
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Api-Version": "2.0",
    }


def get_chain_for_expiry(instrument_key: str, expiry: date) -> Optional[dict]:
    """
    GET /v2/option/chain?instrument_key=...&expiry_date=YYYY-MM-DD
    Returns parsed JSON dict (Upstox shape) or None on any failure.
    """
    headers = _headers()
    if headers is None:
        return None
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/option/chain",
            params={"instrument_key": instrument_key,
                    "expiry_date": expiry.isoformat()},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return None
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/option/chain status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        return resp.json()
    except Exception as e:
        logger.warning("[upstox_client] /v2/option/chain failed: %s", e)
        return None
```

- [ ] **Step 5: Run the test, confirm it passes**

```bash
pytest tests/unit/test_upstox_client.py::test_get_chain_for_expiry_happy_path -v
```

Expected: PASS

- [ ] **Step 6: Add the failure-mode tests**

Append to `tests/unit/test_upstox_client.py`:

```python
def test_get_chain_for_expiry_returns_none_on_401(caplog):
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(401, json={"error": "expired"})
        )
        with caplog.at_level("ERROR"):
            result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None
    assert any("AUTH FAILED" in r.message for r in caplog.records)


def test_get_chain_for_expiry_returns_none_on_5xx():
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(503)
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None


def test_get_chain_for_expiry_returns_none_on_network_error():
    from src.broker.upstox_client import get_chain_for_expiry
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            side_effect=httpx.ConnectError("boom")
        )
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None


def test_get_chain_for_expiry_returns_none_when_token_missing(monkeypatch, caplog):
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    from src.broker.upstox_client import get_chain_for_expiry
    with caplog.at_level("WARNING"):
        result = get_chain_for_expiry("NSE_INDEX|Nifty 50", date(2026, 4, 30))
    assert result is None
    assert any("no access token" in r.message for r in caplog.records)
```

- [ ] **Step 7: Run all tests in the file, confirm all pass**

```bash
pytest tests/unit/test_upstox_client.py -v
```

Expected: 5 passed.

- [ ] **Step 8: Commit**

```bash
git add src/broker/__init__.py src/broker/upstox_client.py tests/unit/test_upstox_client.py
git commit -m "feat(broker): upstox_client.get_chain_for_expiry with auth + failure handling"
```

---

## Task 2: Add `upstox_client.get_spot`

**Files:**
- Modify: `src/broker/upstox_client.py` (add function)
- Modify: `tests/unit/test_upstox_client.py` (add tests)

- [ ] **Step 1: Write the failing happy-path test**

Append to `tests/unit/test_upstox_client.py`:

```python
def test_get_spot_happy_path():
    from src.broker.upstox_client import get_spot
    # Upstox uses ':' as separator in response keys, '|' in request
    fixture = {
        "status": "success",
        "data": {
            "NSE_INDEX:Nifty 50": {"last_price": 24523.75, "instrument_token": "..."}
        },
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot == 24523.75


def test_get_spot_returns_none_on_failure():
    from src.broker.upstox_client import get_spot
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(401)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None


def test_get_spot_returns_none_when_data_missing():
    from src.broker.upstox_client import get_spot
    fixture = {"status": "success", "data": {}}
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        spot = get_spot("NSE_INDEX|Nifty 50")
    assert spot is None
```

- [ ] **Step 2: Run, confirm three new tests fail**

```bash
pytest tests/unit/test_upstox_client.py -v
```

Expected: 3 failures (`AttributeError`/`ImportError` on `get_spot`).

- [ ] **Step 3: Add the implementation**

Append to `src/broker/upstox_client.py`:

```python
def get_spot(instrument_key: str) -> Optional[float]:
    """
    GET /v2/market-quote/ltp?instrument_key=...
    Returns last-traded price as float or None on any failure.

    Note: Upstox returns the instrument key with ':' separator in the
    response data dict, even when the request used '|'. We extract by
    grabbing the single value of `data` rather than keying by name.
    """
    headers = _headers()
    if headers is None:
        return None
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/market-quote/ltp",
            params={"instrument_key": instrument_key},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return None
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/market-quote/ltp status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return None
        data = resp.json().get("data", {})
        if not data:
            return None
        # Take the only value (we asked for one instrument)
        first = next(iter(data.values()))
        price = first.get("last_price")
        return float(price) if price is not None else None
    except Exception as e:
        logger.warning("[upstox_client] /v2/market-quote/ltp failed: %s", e)
        return None
```

- [ ] **Step 4: Run, confirm all tests pass**

```bash
pytest tests/unit/test_upstox_client.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add src/broker/upstox_client.py tests/unit/test_upstox_client.py
git commit -m "feat(broker): upstox_client.get_spot via /v2/market-quote/ltp"
```

---

## Task 3: Add `upstox_client.get_expiries`

**Files:**
- Modify: `src/broker/upstox_client.py` (add function)
- Modify: `tests/unit/test_upstox_client.py` (add tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_upstox_client.py`:

```python
def test_get_expiries_returns_sorted_unique_dates():
    from src.broker.upstox_client import get_expiries
    # Upstox /v2/option/contract returns one row per (expiry, strike, CE|PE)
    # so the same expiry repeats many times; we must dedupe.
    fixture = {
        "status": "success",
        "data": [
            {"expiry": "2026-05-29", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-29", "strike_price": 24500, "instrument_type": "PE"},
            {"expiry": "2026-04-30", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24550, "instrument_type": "CE"},
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == [
        date(2026, 4, 30), date(2026, 5, 8), date(2026, 5, 29),
    ]


def test_get_expiries_returns_empty_on_failure():
    from src.broker.upstox_client import get_expiries
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(503)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == []


def test_get_expiries_skips_unparseable_dates():
    from src.broker.upstox_client import get_expiries
    fixture = {
        "status": "success",
        "data": [
            {"expiry": "2026-04-30", "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "garbage",    "strike_price": 24500, "instrument_type": "CE"},
            {"expiry": "2026-05-08", "strike_price": 24500, "instrument_type": "CE"},
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        expiries = get_expiries("NSE_INDEX|Nifty 50")
    assert expiries == [date(2026, 4, 30), date(2026, 5, 8)]
```

- [ ] **Step 2: Run, confirm three failures**

```bash
pytest tests/unit/test_upstox_client.py -v
```

Expected: 3 new failures.

- [ ] **Step 3: Add implementation**

Append to `src/broker/upstox_client.py`:

```python
def get_expiries(instrument_key: str) -> list[date]:
    """
    GET /v2/option/contract?instrument_key=...
    Returns sorted unique expiry dates. Empty list on any failure.

    The endpoint returns one row per (expiry, strike, CE|PE) so we dedupe.
    Rows with unparseable expiry strings are silently skipped.
    """
    headers = _headers()
    if headers is None:
        return []
    try:
        resp = httpx.get(
            f"{_base_url()}/v2/option/contract",
            params={"instrument_key": instrument_key},
            headers=headers,
            timeout=15.0,
        )
        if resp.status_code == 401:
            logger.error("[upstox_client] AUTH FAILED — run upstox_login")
            return []
        if resp.status_code != 200:
            logger.warning(
                "[upstox_client] /v2/option/contract status=%s body=%s",
                resp.status_code, resp.text[:200],
            )
            return []
        rows = resp.json().get("data", []) or []
        seen: set[date] = set()
        for row in rows:
            s = row.get("expiry", "")
            try:
                seen.add(datetime.strptime(s, "%Y-%m-%d").date())
            except (ValueError, TypeError):
                continue
        return sorted(seen)
    except Exception as e:
        logger.warning("[upstox_client] /v2/option/contract failed: %s", e)
        return []
```

- [ ] **Step 4: Run, confirm all pass**

```bash
pytest tests/unit/test_upstox_client.py -v
```

Expected: 11 passed.

- [ ] **Step 5: Commit**

```bash
git add src/broker/upstox_client.py tests/unit/test_upstox_client.py
git commit -m "feat(broker): upstox_client.get_expiries via /v2/option/contract"
```

---

## Task 4: `upstox_login` — `.env` rewriter helper

**Files:**
- Create: `src/broker/upstox_login.py` (just the helper for now)
- Create: `tests/unit/test_upstox_login.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/unit/test_upstox_login.py`:

```python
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
```

- [ ] **Step 2: Run, confirm failures**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 4 failures (`ModuleNotFoundError`).

- [ ] **Step 3: Implement the helper**

Create `src/broker/upstox_login.py`:

```python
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
```

- [ ] **Step 4: Run, confirm all pass**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add src/broker/upstox_login.py tests/unit/test_upstox_login.py
git commit -m "feat(broker): upstox_login.rewrite_env_token helper"
```

---

## Task 5: `upstox_login` — token-exchange function

**Files:**
- Modify: `src/broker/upstox_login.py` (add function)
- Modify: `tests/unit/test_upstox_login.py` (add tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/unit/test_upstox_login.py`:

```python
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
```

- [ ] **Step 2: Run, confirm 3 failures**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 3 new failures.

- [ ] **Step 3: Implement**

Append to `src/broker/upstox_login.py`:

```python
import httpx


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
```

- [ ] **Step 4: Run, confirm all pass**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add src/broker/upstox_login.py tests/unit/test_upstox_login.py
git commit -m "feat(broker): upstox_login.exchange_code_for_token"
```

---

## Task 6: `upstox_login` — CLI entry point with browser + local callback server

**Files:**
- Modify: `src/broker/upstox_login.py` (add CLI orchestration)
- Modify: `tests/unit/test_upstox_login.py` (one orchestration test that mocks all I/O)

- [ ] **Step 1: Write the failing test for the orchestration glue**

Append to `tests/unit/test_upstox_login.py`:

```python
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
```

- [ ] **Step 2: Run, confirm 3 new failures**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 3 new failures (run_login / _open_browser / _wait_for_callback_code don't exist yet).

- [ ] **Step 3: Implement the CLI orchestration**

Append to `src/broker/upstox_login.py`:

```python
import http.server
import urllib.parse
import webbrowser
from typing import Optional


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
```

- [ ] **Step 4: Run, confirm all pass**

```bash
pytest tests/unit/test_upstox_login.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add src/broker/upstox_login.py tests/unit/test_upstox_login.py
git commit -m "feat(broker): upstox_login CLI orchestration with browser + local callback server"
```

---

## Task 7: Refactor `chain_fetcher.py` to delegate to Upstox

**Files:**
- Modify: `src/options/chain_fetcher.py` (full rewrite of internals; same public API)
- Modify: `tests/unit/test_chain_fetcher.py` (re-target mocks from NSE to Upstox)

- [ ] **Step 1: Rewrite tests first (TDD)**

Replace the entire contents of `tests/unit/test_chain_fetcher.py` with:

```python
"""Tests for the option chain facade. Mocks Upstox under the hood."""
from datetime import date

import httpx
import pytest
import respx

from src.options.chain_fetcher import (
    get_underlying_spot, get_available_expiries, get_option_premium,
    _SPOT_CACHE, _EXPIRY_CACHE, _CHAIN_CACHE,
)


@pytest.fixture(autouse=True)
def _reset_caches_and_token(monkeypatch):
    _SPOT_CACHE.clear()
    _EXPIRY_CACHE.clear()
    _CHAIN_CACHE.clear()
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("UPSTOX_BASE_URL", "https://api.upstox.com")


def _spot_response(price=24500.0):
    return {
        "status": "success",
        "data": {"NSE_INDEX:Nifty 50": {"last_price": price}},
    }


def _contract_response(expiries):
    return {
        "status": "success",
        "data": [
            {"expiry": e, "strike_price": 24500, "instrument_type": "CE"}
            for e in expiries
        ],
    }


def _chain_response(expiry, strikes):
    return {
        "status": "success",
        "data": [
            {
                "expiry": expiry,
                "strike_price": s["strike"],
                "underlying_spot_price": 24500.0,
                "call_options": {"market_data": {"ltp": s["ce_ltp"]}},
                "put_options":  {"market_data": {"ltp": s["pe_ltp"]}},
            }
            for s in strikes
        ],
    }


# --- get_underlying_spot ---

def test_get_underlying_spot_via_upstox():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=_spot_response(price=24523.75))
        )
        spot = get_underlying_spot("NIFTY")
    assert spot == 24523.75


def test_get_underlying_spot_caches_within_same_day():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(200, json=_spot_response())
        )
        get_underlying_spot("NIFTY")
        get_underlying_spot("NIFTY")
    assert route.call_count == 1


def test_get_underlying_spot_caches_success_only():
    """A failure must not poison the cache — next call retries."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/market-quote/ltp").mock(
            side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=_spot_response(price=24600.0)),
            ]
        )
        first = get_underlying_spot("NIFTY")
        second = get_underlying_spot("NIFTY")
    assert first is None
    assert second == 24600.0
    assert route.call_count == 2


def test_get_underlying_spot_returns_none_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/market-quote/ltp").mock(
            return_value=httpx.Response(401)
        )
        spot = get_underlying_spot("NIFTY")
    assert spot is None


# --- get_available_expiries ---

def test_get_available_expiries_returns_sorted():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=_contract_response(
                ["2026-05-29", "2026-04-30", "2026-05-08"],
            ))
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == [
        date(2026, 4, 30), date(2026, 5, 8), date(2026, 5, 29),
    ]


def test_get_available_expiries_caches_within_same_day():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(200, json=_contract_response(["2026-04-30"]))
        )
        get_available_expiries("NIFTY")
        get_available_expiries("NIFTY")
    assert route.call_count == 1


def test_get_available_expiries_returns_empty_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/contract").mock(
            return_value=httpx.Response(503)
        )
        expiries = get_available_expiries("NIFTY")
    assert expiries == []


# --- get_option_premium ---

def test_get_option_premium_returns_ltp():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium == 50.0


def test_get_option_premium_returns_pe_ltp():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "PE")
    assert premium == 60.0


def test_get_option_premium_returns_none_for_missing_strike():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        premium = get_option_premium("NIFTY", 25000.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_returns_none_when_ltp_missing():
    """CE leg present but no 'ltp' key → None (not 0.0)."""
    fixture = {
        "status": "success",
        "data": [
            {
                "expiry": "2026-04-30",
                "strike_price": 24500.0,
                "underlying_spot_price": 24500.0,
                "call_options": {"market_data": {}},  # no ltp
                "put_options":  {"market_data": {"ltp": 60.0}},
            }
        ],
    }
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=fixture)
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_returns_none_on_failure():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(401)
        )
        premium = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert premium is None


def test_get_option_premium_caches_per_expiry():
    """Two calls for the same (underlying, expiry) hit Upstox once."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/chain").mock(
            return_value=httpx.Response(200, json=_chain_response(
                "2026-04-30",
                [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
            ))
        )
        get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
        get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "PE")
    assert route.call_count == 1


def test_get_option_premium_does_not_cache_failures():
    with respx.mock(base_url="https://api.upstox.com") as mock:
        route = mock.get("/v2/option/chain").mock(
            side_effect=[
                httpx.Response(401),
                httpx.Response(200, json=_chain_response(
                    "2026-04-30",
                    [{"strike": 24500.0, "ce_ltp": 50.0, "pe_ltp": 60.0}],
                )),
            ]
        )
        first = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
        second = get_option_premium("NIFTY", 24500.0, date(2026, 4, 30), "CE")
    assert first is None
    assert second == 50.0
    assert route.call_count == 2


def test_unknown_underlying_returns_none():
    """Symbols not in _INSTRUMENT_KEY map should return None / [] without HTTP."""
    with respx.mock(base_url="https://api.upstox.com") as mock:
        # No mock route set → any HTTP call would raise
        spot = get_underlying_spot("UNKNOWN")
        expiries = get_available_expiries("UNKNOWN")
        premium = get_option_premium("UNKNOWN", 100, date(2026, 4, 30), "CE")
    assert spot is None
    assert expiries == []
    assert premium is None
```

- [ ] **Step 2: Run, confirm failures (the old NSE-shaped chain_fetcher won't satisfy these)**

```bash
pytest tests/unit/test_chain_fetcher.py -v
```

Expected: All tests fail — at minimum `_SPOT_CACHE`/`_EXPIRY_CACHE`/`_CHAIN_CACHE` don't exist yet, and the requests are going to NSE instead of Upstox.

- [ ] **Step 3: Replace `src/options/chain_fetcher.py` with the Upstox-backed implementation**

Replace the entire contents of `src/options/chain_fetcher.py` with:

```python
"""
Index option chain facade for NIFTY + BankNIFTY.

Public interface unchanged from the previous NSE-backed version. Internally
delegates to src.broker.upstox_client. Maps friendly names ('NIFTY',
'BANKNIFTY') to Upstox instrument keys, and owns three per-day caches
(success-only — failures are never cached so they retry on the next call).
"""
import logging
from datetime import date
from typing import Optional

from src.broker.upstox_client import (
    get_chain_for_expiry, get_spot, get_expiries,
)


logger = logging.getLogger(__name__)


_INSTRUMENT_KEY = {
    "NIFTY":     "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
}

# Per-day caches, success-only.
_SPOT_CACHE:   dict[tuple[str, date], float] = {}
_EXPIRY_CACHE: dict[tuple[str, date], list[date]] = {}
_CHAIN_CACHE:  dict[tuple[str, date, date], dict] = {}


def get_underlying_spot(underlying: str) -> Optional[float]:
    """Current spot value of the underlying index. None on any failure."""
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    today = date.today()
    key = (underlying, today)
    if key in _SPOT_CACHE:
        return _SPOT_CACHE[key]
    spot = get_spot(instrument)
    if spot is not None:
        _SPOT_CACHE[key] = spot
    return spot


def get_available_expiries(underlying: str) -> list[date]:
    """Available expiry dates, sorted ascending. Empty list on any failure."""
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return []
    today = date.today()
    key = (underlying, today)
    if key in _EXPIRY_CACHE:
        return _EXPIRY_CACHE[key]
    expiries = get_expiries(instrument)
    if expiries:
        _EXPIRY_CACHE[key] = expiries
    return expiries


def get_option_premium(
    underlying: str, strike: float, expiry: date, option_type: str,
) -> Optional[float]:
    """
    Last traded price for a specific contract.
    `option_type` is 'CE' or 'PE'. Returns None if contract not in chain.
    """
    instrument = _INSTRUMENT_KEY.get(underlying)
    if instrument is None:
        return None
    today = date.today()
    cache_key = (underlying, expiry, today)
    chain = _CHAIN_CACHE.get(cache_key)
    if chain is None:
        chain = get_chain_for_expiry(instrument, expiry)
        if chain is None:
            return None
        _CHAIN_CACHE[cache_key] = chain

    rows = chain.get("data", []) or []
    for row in rows:
        if float(row.get("strike_price", -1)) != float(strike):
            continue
        leg_key = "call_options" if option_type == "CE" else "put_options"
        leg = row.get(leg_key) or {}
        market = leg.get("market_data") or {}
        price = market.get("ltp")
        if price is None:
            return None
        try:
            return float(price)
        except (ValueError, TypeError):
            return None
    return None
```

- [ ] **Step 4: Run all chain_fetcher tests, confirm all pass**

```bash
pytest tests/unit/test_chain_fetcher.py -v
```

Expected: 15 passed.

- [ ] **Step 5: Run the full options-test suite to confirm no caller broke**

```bash
pytest tests/unit/test_chain_fetcher.py tests/unit/test_strike_picker.py tests/unit/test_translation_job.py tests/unit/test_proactive_job.py tests/unit/test_options_ledger_helpers.py tests/unit/test_mtm_options_dispatch.py tests/unit/test_email_templates_options.py tests/unit/test_ledger_writer_options.py tests/integration/test_phase4b_translation_e2e.py tests/integration/test_phase4b_proactive_straddle_e2e.py tests/integration/test_phase4b_cooldown.py -v
```

Expected: All pass. The translation/proactive jobs and integration tests use respx but stub out `chain_fetcher` directly via patching or pre-loaded cache, so they shouldn't care that the underlying source changed.

If any test fails because it patched the internal `_CACHE` symbol that no longer exists, fix that test to patch `_CHAIN_CACHE` (or the equivalent new cache) instead. Document each fix inline as a one-line comment.

- [ ] **Step 6: Commit**

```bash
git add src/options/chain_fetcher.py tests/unit/test_chain_fetcher.py
git commit -m "refactor(options): chain_fetcher delegates to upstox_client

Same public interface (get_underlying_spot, get_available_expiries,
get_option_premium); internals replaced. NIFTY/BANKNIFTY mapped to Upstox
instrument keys. Three success-only per-day caches. NSE-specific code
removed."
```

If you had to fix any caller-test in step 5, include those files in the commit too.

---

## Task 8: Documentation — `.env.example` + `docs/setup-upstox.md`

**Files:**
- Create or modify: `.env.example`
- Create: `docs/setup-upstox.md`

- [ ] **Step 1: Check whether `.env.example` already exists**

```bash
ls -la .env.example 2>/dev/null && cat .env.example
```

If it exists, modify it (next step). If not, create it from `.env`'s structure.

- [ ] **Step 2: Add Upstox keys to `.env.example`**

Append (or insert in a logical position — after other API key blocks) the following block. If `.env.example` doesn't exist yet, create it with at least this block:

```bash
# === Upstox broker API (option chain data) ===
# Create app at https://account.upstox.com/developer/apps
# Set redirect URI to exactly the value below before using.
UPSTOX_API_KEY=
UPSTOX_API_SECRET=
UPSTOX_REDIRECT_URI=http://localhost:5000/callback
# Rotated daily — set by `python -m src.broker.upstox_login`
UPSTOX_ACCESS_TOKEN=
# Optional: override for sandbox / staging
# UPSTOX_BASE_URL=https://api.upstox.com
```

- [ ] **Step 3: Create the setup doc**

Create `docs/setup-upstox.md`:

```markdown
# Upstox broker setup

The option-chain pipeline (Phase 4b-i) fetches NIFTY/BankNIFTY data via
Upstox. This is a one-time setup, then a 10-second daily token refresh.

## One-time

1. **Open an Upstox account** at https://upstox.com (KYC required, ~1 day).
2. **Create an API app** at https://account.upstox.com/developer/apps:
   - Name: anything (e.g. "stock-codd-local")
   - Redirect URI: **exactly** `http://localhost:5000/callback`
     (must match `UPSTOX_REDIRECT_URI` in `.env`)
3. **Copy the app's API key + secret** into your `.env`:
   ```
   UPSTOX_API_KEY=<from app page>
   UPSTOX_API_SECRET=<from app page>
   UPSTOX_REDIRECT_URI=http://localhost:5000/callback
   UPSTOX_ACCESS_TOKEN=
   ```

## Daily (every morning before scheduler runs)

```bash
python -m src.broker.upstox_login
```

The script will:
1. Open your default browser to Upstox's OAuth page
2. You log in (with TOTP if 2FA enabled) and approve
3. Upstox redirects to `localhost:5000/callback`
4. The script captures the code, exchanges it for an `access_token`, and
   rewrites that single line in `.env`

Tokens expire at ~3:30 AM IST. If the scheduler runs after then without a
fresh token, you'll see `[upstox_client] AUTH FAILED — run upstox_login`
in `/scheduler/runs` summaries with `0 emitted; ... no_quote` skips.

## Troubleshooting

- **Browser doesn't open:** copy the URL printed to terminal and paste it
  manually into a browser.
- **"This site can't be reached" on the redirect:** the local server is
  short-lived (handles one request then exits). Re-run the command.
- **Port 5000 in use:** change `UPSTOX_REDIRECT_URI` in both `.env` and
  the Upstox app settings to a free port.
- **`AUTH FAILED` mid-day:** Upstox sometimes invalidates tokens early
  (e.g. after a password change). Re-run `python -m src.broker.upstox_login`.
```

- [ ] **Step 4: Verify nothing else needs updating**

```bash
grep -rn "NSE" src/options/ docs/ 2>/dev/null
```

Expected: only matches in comments referencing the *old* NSE source. If you find a stale "we fetch NIFTY data from NSE" line in any doc or comment, update it to reference Upstox.

- [ ] **Step 5: Commit**

```bash
git add .env.example docs/setup-upstox.md
git commit -m "docs(broker): Upstox setup instructions + .env.example keys"
```

---

## Self-Review Checklist (run after Task 8)

- [ ] All 8 commits land on the branch with no skipped tasks.
- [ ] `pytest tests/unit/ tests/integration/ -v` is green.
- [ ] No reference to `nseindia.com` remains in `src/`. Run:
  `grep -rn "nseindia" src/`
- [ ] `chain_fetcher`'s public API is byte-for-byte unchanged. Run:
  `python -c "from src.options.chain_fetcher import get_underlying_spot, get_available_expiries, get_option_premium; print('OK')"`
- [ ] User has done Upstox account setup (out-of-band; this plan doesn't cover it).
- [ ] User has run `python -m src.broker.upstox_login` and `.env` shows a fresh `UPSTOX_ACCESS_TOKEN`.
- [ ] Smoke test: re-run the synthetic-chain DB seed from earlier *but without the cache injection*, fire `option_translation_job()`, see a real PaperTrade with a real entry price land. Verify via:
  ```python
  from src.data.database import SessionLocal, PaperTrade
  db = SessionLocal()
  for t in db.query(PaperTrade).filter_by(asset_class="option").all():
      print(t.ticker, t.entry_price, t.status)
  ```
