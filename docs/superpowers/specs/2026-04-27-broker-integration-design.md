# Broker Integration (Upstox) — Design

**Date:** 2026-04-27
**Status:** Approved, pending implementation plan
**Phase:** 4b-ii (broker integration; prerequisite for re-enabling 4b-i live and starting 4b-iii)

## Background

Phase 4b-i shipped a complete index-options pipeline (translation job, proactive
straddle job, ledger writes, email rendering) that passed all unit tests with
respx-mocked NSE responses. A live smoke test on 2026-04-27 surfaced that the
NSE option-chain endpoint (`/api/option-chain-indices`) is gated by Akamai bot
detection: every request returns HTTP 200 with body `{}` and an `_abck`
cookie containing `~-1~` (the Akamai "challenge not passed" marker). Pure-HTTP
clients cannot bypass this without solving the JavaScript challenge.

The downstream pipeline (BrainCall + PaperTrade writes, atomic commits, dedup,
straddle pairing, scheduler logging) was verified end-to-end by injecting a
synthetic chain into the cache. The blocker is exclusively the upstream fetch.

This design replaces the NSE source with the **Upstox broker API**, chosen
because (1) it is free for personal use, (2) it has an official Python SDK,
(3) it provides everything Phase 4b-iii (MCX commodity options) will need.

## Scope

**In scope (Scope A — option chain only):**
- Replace `src/options/chain_fetcher.py` internals with Upstox calls.
- New `src/broker/upstox_client.py` — thin HTTP/SDK wrapper.
- New `src/broker/upstox_login.py` — CLI helper for daily OAuth refresh.
- Tests for both new modules; existing `chain_fetcher` tests refactored to mock
  Upstox endpoints instead of NSE.
- Update `.env.example` and any setup docs.

**Out of scope (deferred):**
- Replacing yfinance for daily-close equity prices (`src/notifier/price_fetcher.py`).
- Live order routing — system stays paper-trading only.
- Automated daily token refresh (Selenium/TOTP). Manual M1 flow only.
- Schema-migration tooling (Alembic). Tracked separately; not blocking this work.

## Non-Goals

- A pluggable multi-broker abstraction. Single broker (Upstox) is hard-coded.
  If we ever swap brokers, we'll refactor then — not pre-build for it.
- Bypassing Akamai on the NSE endpoint. We are abandoning that source.
- Real-time streaming / WebSocket. The existing 5-minute polling cadence is
  fine for paper trading.

## Architecture

Three modules with single responsibilities:

```
.env
  UPSTOX_API_KEY, UPSTOX_API_SECRET, UPSTOX_REDIRECT_URI, UPSTOX_ACCESS_TOKEN
                              │
                              ▼
src/broker/upstox_login.py   ──── writes UPSTOX_ACCESS_TOKEN back to .env
   (CLI, run daily by user)        after completing OAuth handshake
                              │
                              ▼
src/broker/upstox_client.py  ──── reads UPSTOX_ACCESS_TOKEN at call time
   get_chain_for_expiry()           Bearer-auths Upstox REST calls
   get_spot()                       returns parsed JSON (no caching here)
   get_expiries()
                              │
                              ▼
src/options/chain_fetcher.py ──── translates NIFTY/BANKNIFTY → instrument keys
   get_underlying_spot()            owns the per-day cache (unchanged contract)
   get_available_expiries()         translates errors → None / []
   get_option_premium()
                              │
                              ▼
   existing callers: translation_job, proactive_job, strike_picker,
                     notifier/jobs.py — NO CHANGES
```

### Module: `src/broker/upstox_client.py`

Thin REST client. No state beyond a module-level `_TOKEN_CACHE` that re-reads
`UPSTOX_ACCESS_TOKEN` from environment on each call (so a refresh during a
running process is picked up without restart).

Public functions:

```python
def get_chain_for_expiry(instrument_key: str, expiry: date) -> Optional[dict]:
    """
    GET /v2/option/chain?instrument_key=...&expiry_date=YYYY-MM-DD
    Returns parsed JSON dict (Upstox shape) or None on failure.
    """

def get_spot(instrument_key: str) -> Optional[float]:
    """
    GET /v2/market-quote/ltp?instrument_key=...
    Returns last-traded price as float or None on failure.
    """

def get_expiries(instrument_key: str) -> list[date]:
    """
    GET /v2/option/contract?instrument_key=...
    Returns sorted list of expiry dates. Empty list on failure.
    """
```

Headers on every call:
```
Authorization: Bearer <UPSTOX_ACCESS_TOKEN>
Accept: application/json
Api-Version: 2.0
```

Endpoints use base URL `https://api.upstox.com`, configurable via
`UPSTOX_BASE_URL` env var (for sandbox/staging if ever needed; defaults to prod).

### Module: `src/broker/upstox_login.py`

CLI script. Entry point: `python -m src.broker.upstox_login`.

Flow:
1. Read `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI` from `.env`.
2. Spin up a tiny `http.server.HTTPServer` on the port from REDIRECT_URI
   (default 5000), waiting for one GET on `/callback`.
3. Open browser via `webbrowser.open(...)` to Upstox's OAuth URL:
   `https://api.upstox.com/v2/login/authorization/dialog?client_id=...&redirect_uri=...&response_type=code`
4. User logs in; Upstox redirects to `http://localhost:5000/callback?code=...`.
5. Local server captures the `code`, then POSTs to
   `/v2/login/authorization/token` with code + secret to get `access_token`.
6. Rewrite `.env` in place: regex-replace the `UPSTOX_ACCESS_TOKEN=` line,
   leaving every other line (and ordering, and comments) untouched. Use a
   temp-file + `os.replace` for atomicity.
7. Print success + token expiry timestamp.

Failure modes (each prints a clear error and exits non-zero):
- Missing API_KEY/SECRET/REDIRECT_URI in `.env`
- Browser doesn't complete callback within 120 seconds
- Upstox token exchange returns non-200
- `.env` not writable

### Module: `src/options/chain_fetcher.py` (refactored)

Public API stays identical:

```python
def get_underlying_spot(underlying: str) -> Optional[float]
def get_available_expiries(underlying: str) -> list[date]
def get_option_premium(underlying, strike, expiry, option_type) -> Optional[float]
```

Internal changes:

- Drop `NSE_BASE`, `NSE_HEADERS`, `get_chain` entirely.
- Add `_INSTRUMENT_KEY` map: `{"NIFTY": "NSE_INDEX|Nifty 50", "BANKNIFTY": "NSE_INDEX|Nifty Bank"}`.
- Three caches replace the single `_CACHE`:
  - `_SPOT_CACHE: dict[tuple[str, date], Optional[float]]` — same per-day, success-only semantics
  - `_EXPIRY_CACHE: dict[tuple[str, date], list[date]]` — per-symbol per-day
  - `_CHAIN_CACHE: dict[tuple[str, date, date], dict]` — keyed by `(underlying, expiry, today)` because Upstox returns one chain per expiry per call
- All caches: success-only (don't cache failures — same fix we applied in
  `8d2b068` for the NSE version).
- Each public function delegates to `upstox_client` for cache misses.

### Data flow (one `get_option_premium` call)

```
get_option_premium("NIFTY", 24500, 2026-04-30, "CE")
  → check _CHAIN_CACHE for ("NIFTY", 2026-04-30, today) → miss
  → upstox_client.get_chain_for_expiry("NSE_INDEX|Nifty 50", 2026-04-30)
      → GET /v2/option/chain?instrument_key=NSE_INDEX%7CNifty%2050&expiry_date=2026-04-30
      → parse JSON
  → _CHAIN_CACHE[...] = parsed
  → walk parsed["data"] for strike=24500, type=CE → return last_price (or None)
```

Upstox's response shape for `/v2/option/chain` (per docs):
```json
{
  "status": "success",
  "data": [
    { "strike_price": 24500, "expiry": "2026-04-30",
      "call_options": { "market_data": { "ltp": 50.0, ... }, ... },
      "put_options":  { "market_data": { "ltp": 50.0, ... }, ... } },
    ...
  ]
}
```

Mapping to internal `option_type`:
- `"CE"` → `row["call_options"]["market_data"]["ltp"]`
- `"PE"` → `row["put_options"]["market_data"]["ltp"]`

## Failure handling

| Failure | Visibility | Behavior |
|---|---|---|
| `UPSTOX_ACCESS_TOKEN` missing/empty | Log `[upstox_client] no access token — run upstox_login` once per process | Return None / [] |
| 401 from Upstox (token expired) | Log `[upstox_client] AUTH FAILED — run upstox_login` (loud, every occurrence) | Return None / [] |
| 4xx other | Log status + body[:200] | Return None / [] |
| 5xx | Log | Return None / [] |
| Network/timeout | Log | Return None / [] |
| Malformed JSON | Log | Return None / [] |

The pattern matches what `chain_fetcher` already does — never raise from a
fetcher; downstream jobs handle None as "no quote available, skip this call"
and record the skip count in `scheduler_job_runs.summary`.

The 401 case is loud because it requires user action (re-run login). All other
failures are quiet because they're transient and the next 5-min job tick will
retry.

## Configuration

`.env` additions:

```bash
# Upstox broker API (for option chain data)
UPSTOX_API_KEY=
UPSTOX_API_SECRET=
UPSTOX_REDIRECT_URI=http://localhost:5000/callback
UPSTOX_ACCESS_TOKEN=         # rotates daily; set by `python -m src.broker.upstox_login`
UPSTOX_BASE_URL=https://api.upstox.com   # optional override; defaults to prod
```

Setup steps (will go in `.env.example` and a short `docs/setup-upstox.md`):

1. Create Upstox account + complete KYC.
2. Visit https://account.upstox.com/developer/apps → create new app.
3. Set redirect URI to exactly `http://localhost:5000/callback`.
4. Copy app's API key + secret into `.env`.
5. Run `python -m src.broker.upstox_login` to get the first `UPSTOX_ACCESS_TOKEN`.
6. Repeat step 5 each morning before the scheduler runs (token expires ~3:30 AM IST).

## Testing strategy

### Unit tests (all use `respx` to mock Upstox HTTP)

- `tests/unit/test_upstox_client.py` (~6 tests):
  - `test_get_chain_for_expiry_happy_path`
  - `test_get_spot_happy_path`
  - `test_get_expiries_happy_path` (sorts ascending)
  - `test_401_returns_none_and_logs_auth_failure`
  - `test_5xx_returns_none`
  - `test_network_error_returns_none`
  - `test_missing_token_returns_none`

- `tests/unit/test_upstox_login.py` (~3 tests):
  - `test_env_rewrite_preserves_other_keys` (write a temp .env with mixed keys, run rewrite, assert order + non-target keys preserved)
  - `test_token_exchange_success_writes_env`
  - `test_token_exchange_failure_exits_nonzero`
  - (Browser/HTTPServer interaction is mocked; we don't actually open a browser in tests.)

- `tests/unit/test_chain_fetcher.py` (refactor existing):
  - Drop NSE-specific tests (`test_get_chain_does_not_cache_failures`,
    `test_get_option_premium_returns_none_when_lastprice_missing`); replace
    with equivalent Upstox-shaped versions:
    - `test_get_underlying_spot_caches_success_only`
    - `test_get_option_premium_returns_none_for_missing_ltp`
  - Existing tests for symbol mapping, expiry sort, strike walk: keep,
    re-target the respx mocks.

### Manual smoke test (post-implementation)

User runs:
1. `python -m src.broker.upstox_login` (gets first token)
2. `python -c "from src.options.chain_fetcher import get_underlying_spot; print(get_underlying_spot('NIFTY'))"` (sanity)
3. The DB-seed + job-fire script we used in this smoke session, but without the synthetic-chain injection.

Expected: real spot, real expiries, real premium → real PaperTrade with real
entry price.

## Implementation Order

1. `src/broker/upstox_client.py` + tests
2. `src/broker/upstox_login.py` + tests
3. Refactor `src/options/chain_fetcher.py` + update its tests
4. Update `.env.example` and write `docs/setup-upstox.md`
5. User does broker account setup + first login
6. End-to-end smoke test with real Upstox credentials

Steps 1–4 are pure code/test work. Steps 5–6 require user action.

## Out-of-band: schema migration gap

The smoke test also surfaced that `Base.metadata.create_all()` doesn't add
columns to existing tables, so any DB created before Phase 4a is missing
several columns and crashes on the first query. This is a real prod risk if
the actual deployment DB is long-lived, but it is **not blocking** broker
integration. Tracked separately as a follow-up: pick between
"add Alembic" vs "document a drop-and-recreate procedure". To revisit after
Phase 4b-iii.
