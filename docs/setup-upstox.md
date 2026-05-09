# Upstox broker setup

The option-chain pipeline (Phase 4b-i) fetches NIFTY/BankNIFTY data via
Upstox. This is a one-time setup, then a 10-second daily token refresh.

## Prerequisites

1. Python 3.11+ with the project's virtualenv activated.
2. `pip install -r requirements.txt` from the repo root.

## One-time

1. **Open an Upstox account** at https://upstox.com (KYC required, ~1 day).
2. **Create an API app** at https://account.upstox.com/developer/apps:
   - Name: anything (e.g. "stock-codd-local")
   - Redirect URI: **exactly** `http://localhost:5000/callback`
     (must match `UPSTOX_REDIRECT_URI` in `.env`)
   - If these don't match exactly (including trailing slash and `http` vs `https`),
     Upstox will reject the login attempt with "redirect_uri mismatch" before the
     code reaches your terminal — fix both sides and retry.
3. **Copy the app's API key + secret** into your `.env`:
   ```
   UPSTOX_API_KEY=<from app page>
   UPSTOX_API_SECRET=<from app page>
   UPSTOX_REDIRECT_URI=http://localhost:5000/callback
   UPSTOX_ACCESS_TOKEN=
   ```
4. **Enable MCX (Commodity Derivatives) segment** in your Upstox app's Active
   Segments page, in addition to NSE Equity Derivatives. Without MCX enabled,
   commodity option chain fetches return empty and `commodity_emit` /
   `commodity_proactive` jobs will record `0 emitted; ... no_quote` skips.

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

The token rotates at ~3:30 AM IST, so run this command before market open
(the `option_translation` job fires every 5 minutes around the clock and
will start hitting Upstox the moment markets open at 09:15 IST). If you
forget, you'll see `[upstox_client] AUTH FAILED — run upstox_login` in
`/scheduler/runs` summaries with `0 emitted; ... no_quote` skips —
re-run the command and the next 5-minute tick will recover.

## Troubleshooting

- **Browser doesn't open:** copy the URL printed to terminal and paste it
  manually into a browser.
- **"This site can't be reached" on the redirect:** the local server is
  short-lived (handles one request then exits). Re-run the command.
- **Port 5000 in use:** change `UPSTOX_REDIRECT_URI` in both `.env` and
  the Upstox app settings to a free port.
- **`AUTH FAILED` mid-day:** Upstox sometimes invalidates tokens early
  (e.g. after a password change). Re-run `python -m src.broker.upstox_login`.
- **Commodity jobs always show `no_quote`:** check that MCX (Commodity
  Derivatives) is enabled in your Upstox app's Active Segments. The chain
  fetcher cannot distinguish "MCX disabled" from "transient network error" —
  both surface as empty data downstream.

## Sandbox mirror (paper trading via Upstox sandbox)

To have every paper-trade open and close also placed in the Upstox **sandbox**
environment so you can see the brain's portfolio in the Upstox app:

1. Create a **separate** Upstox developer app for sandbox use at
   https://account.upstox.com/developer/apps. Use a different name from your
   live app (e.g. `stock-codd-sandbox`). Same redirect URI rules.
2. Note its API key + secret. **Do not reuse the live app's credentials.**
3. Find Upstox's sandbox base URL from their developer docs (typically
   `https://api-sandbox.upstox.com`).
4. Update `.env`:
   ```
   UPSTOX_BASE_URL=https://api-sandbox.upstox.com
   UPSTOX_API_KEY=<sandbox-app-api-key>
   UPSTOX_API_SECRET=<sandbox-app-api-secret>
   UPSTOX_ACCESS_TOKEN=
   BROKER_MIRROR_ENABLED=1
   ```
5. Run the OAuth login (same script, just runs against the sandbox app now):
   ```
   python -m src.broker.upstox_login
   ```
6. Restart the backend.

Each new paper trade will fire a market order against the sandbox endpoint.
Inspect outcomes:

```
sqlite3 test.db "SELECT * FROM sandbox_orders ORDER BY id DESC LIMIT 10;"
```

Daily digest emails will include a line: `Sandbox mirror: X sent, Y errors`.
Failed mirrors do **not** affect the local paper-trade ledger.

Out of scope today (will be added later if needed):
- Backfill of existing open paper trades to sandbox
- Auto-retry of failed mirrors
- Cash / position reconciliation
- Mutual fund mirror (Upstox sandbox doesn't support MF orders)
- Bare MCX commodity signals (these are spot signals, not orderable)
