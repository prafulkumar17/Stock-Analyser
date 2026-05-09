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

### Two apps, two configs

This setup uses **two** Upstox developer apps simultaneously:

- The **Algo Trading (live)** app provides real market data (option chains,
  spot prices, MCX). Already set up per the section above. Read by all the
  read-only Upstox client functions.
- The **Sandbox** app provides a simulated order endpoint. Used only by
  `paper_broker.mirror_open` / `mirror_close` to push paper trades.

If you only have the live app, the sandbox mirror cannot run. If you only
have the sandbox app, the brain's data fetches will return fake/stale
data and produce poor decisions — don't do that.

### Setup

1. Create a **separate** Upstox sandbox developer app at
   https://account.upstox.com/developer/apps under the **Sandbox** tab.
   Use any redirect URI (we don't OAuth-flow against sandbox).
2. From the Sandbox tab in your Upstox developer dashboard, copy the
   long-lived **Access Token** displayed on the app's row. (It's already
   issued — no OAuth needed. Sandbox tokens last for ~1 month.)
3. Add the sandbox-only variables to `.env` alongside your existing
   live config (do NOT replace your live `UPSTOX_*` variables):
   ```
   UPSTOX_SANDBOX_BASE_URL=https://api-sandbox.upstox.com
   UPSTOX_SANDBOX_ACCESS_TOKEN=<paste sandbox token here>
   BROKER_MIRROR_ENABLED=1
   ```
4. Restart the backend.

Each new paper trade fires a market order against the sandbox endpoint.
Your live `UPSTOX_BASE_URL` / `UPSTOX_ACCESS_TOKEN` are untouched — the
brain continues to fetch live data as before.

### Verifying

```
sqlite3 test.db "SELECT * FROM sandbox_orders ORDER BY id DESC LIMIT 10;"
```

Daily digest emails include a line `Sandbox mirror: X sent, Y errors`
(only when `BROKER_MIRROR_ENABLED=1`).

### Out of scope today
- Backfill of existing open paper trades to sandbox
- Auto-retry of failed mirrors
- Cash / position reconciliation
- Mutual fund mirror (Upstox sandbox doesn't support MF orders)
- Bare MCX commodity signals (these are spot signals, not orderable)
