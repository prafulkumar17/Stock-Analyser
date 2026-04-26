# Email Notifier + Excel Paper-Trade Ledger — Design Spec (Phase 3)

**Status:** Approved (pending user review)
**Phase:** 3 of 4
**Date:** 2026-04-26
**Builds on:** Phase 1 (`docs/superpowers/specs/2026-04-26-cross-asset-reasoning-design.md`) + Phase 2 (`docs/superpowers/specs/2026-04-26-scheduler-and-sectors-design.md`)

---

## Context

Phases 1 and 2 produced a 24/7 brain that emits sector-tagged BUY/SELL/REVERSE calls into the `brain_calls` table — but **nothing tells the user about them**, and **nothing tracks how well the brain is doing**. Phase 3 closes both gaps:

1. **Email notifier** sends an instant email for the highest-conviction calls and a daily digest for everything else, so the user has a real channel for the autonomous output.
2. **Paper-trade ledger** auto-creates a pseudo-trade for every emitted call, marks them to market daily, evaluates exit triggers (stop / target / time / reverse), and writes a 4-sheet Excel workbook with the data the user needs to grade the brain — especially the **per-cell P&L** that lets them empirically validate (or kill) each `(tier × conflict)` cell of the 3×3 segregation from Phase 1.

This is the user-facing layer. After Phase 3 the user receives emails, opens the Excel file, and answers the only question that matters: "is this thing actually picking winners?"

---

## Design decisions (locked-in)

| # | Decision | Choice |
|---|---|---|
| 1 | Email cadence | **Hybrid:** instant emails for `tier=1, conflict=Confirmed, conviction≥0.75` calls. Daily digest at 16:30 IST for everything else, *plus* full review of the day. |
| 2 | Pseudo-trade rules + sizing | **Every emitted call → one pseudo-trade,** tagged with its `(tier, conflict)` cell. **Fixed sizing: ₹10,000 per trade** out of a **₹10,00,000 (10L) virtual portfolio.** Uniform sizing isolates per-cell *correctness* from per-trade *weighting* — clean signal for grading the 9 cells. |
| 3 | Position close logic + MTM | **Daily check at 15:35 IST** (after market close). For each open position, fetch today's close via yfinance. Close on first trigger: stop hit (`close ≤ stop` for BUY → close at stop), target hit (`close ≥ target` for BUY → close at target), time horizon expired (close at today's close), or REVERSE call from brain (close at today's close). For SELL positions, the comparisons flip. **Daily-close granularity** (intraday wicks below stop don't trigger). Mark unrealized P&L for still-open positions. |
| 4 | Email transport | **Gmail SMTP via app password.** Two accounts: separate sender (`praful.batman17@gmail.com`) and recipient (`praful.kumar1710@gmail.com`). Credentials in `.env`. Confirmed working via one-off smoke test before this spec. |
| 5 | Excel structure | **Single workbook, 4 sheets:** `Open Positions`, `Closed Positions`, `Per-Cell Summary` (3×3 grid + totals), `Daily Equity Curve`. Atomic write (temp + rename) so it's safe to have open in Excel during job runs. File location: `./ledger.xlsx` at project root. |

---

## Architecture

### Module layout

```
src/notifier/
├── __init__.py
├── email_sender.py          # SMTP plumbing — send_html_email() with multipart text/html
├── email_templates.py       # render_instant_call_email() + render_daily_digest()
├── ledger.py                # PaperTradeLedger — open/close/MTM business logic
├── ledger_writer.py         # openpyxl writer — 4-sheet workbook, atomic write
├── jobs.py                  # 3 new scheduler jobs (registered in Phase 2's scheduler)
└── price_fetcher.py         # Daily-close prices via yfinance, with per-day cache
```

### Three new scheduler jobs

These get registered in Phase 2's `src/scheduler/scheduler.py:start()` alongside the existing 4 (so 7 jobs total).

| Job | Cadence (IST) | Purpose |
|---|---|---|
| `instant_emit_job` | every 5 min | For new `brain_calls` rows since last run: open one pseudo-trade per call (always). **If `direction='REVERSE'`,** also close any open `paper_trade` on the same ticker with the opposite direction (`exit_reason='closed_reverse'`, exit at today's last known price). Send an instant email for any call matching `tier=1, conflict=Confirmed, conviction≥0.75`. |
| `mark_to_market_job` | daily 15:35 | For every open position: fetch today's close, evaluate exit triggers, close if any hit, otherwise update unrealized P&L. Then rewrite Excel. |
| `daily_digest_job` | daily 16:30 | Aggregate today's calls + today's closes into one HTML email summary. Includes per-cell stats and the cumulative equity-curve point. |

### Data layer additions (in `src/data/database.py`)

```python
class PaperTrade(Base):
    """Pseudo-trade — one per emitted brain_call. Carries position lifecycle + P&L."""
    __tablename__ = "paper_trades"

    trade_id          = Column(String, primary_key=True)
    call_id           = Column(String, ForeignKey('brain_calls.call_id'),
                               unique=True, nullable=False, index=True)
    ticker            = Column(String, index=True)
    direction         = Column(String)                  # BUY / SELL / REVERSE
    sector            = Column(String, index=True)
    tier              = Column(Integer)                 # 1 / 2 / 3
    conflict_bucket   = Column(String)                  # Confirmed / News-only / Conflicted
    generated_by      = Column(String)                  # news_event / proactive

    # Sizing — fixed per design decision 2
    notional_inr      = Column(Float)                   # 10000.00
    entry_price       = Column(Float)
    quantity          = Column(Float)                   # notional / entry_price
    stop_loss         = Column(Float, nullable=True)
    target_price      = Column(Float, nullable=True)
    time_horizon_days = Column(Integer)
    expires_at        = Column(DateTime)

    # Lifecycle
    opened_at         = Column(DateTime, default=datetime.utcnow)
    status            = Column(String, default='open', index=True)
                        # 'open' | 'closed_target' | 'closed_stop'
                        # | 'closed_time' | 'closed_reverse' | 'closed_data_lost'
    closed_at         = Column(DateTime, nullable=True)
    exit_price        = Column(Float, nullable=True)
    exit_reason       = Column(String, nullable=True)
    realized_pnl_inr  = Column(Float, nullable=True)
    realized_pnl_pct  = Column(Float, nullable=True)
    unrealized_pnl_inr = Column(Float, nullable=True)   # MTM updated daily for open positions
    last_marked_at    = Column(DateTime, nullable=True)
    current_price     = Column(Float, nullable=True)    # Last MTM price


class EmailLog(Base):
    """Per-email audit + dedup gate."""
    __tablename__ = "email_log"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    sent_at         = Column(DateTime, default=datetime.utcnow)
    email_type      = Column(String)                    # 'instant_call' | 'daily_digest'
    recipient       = Column(String)
    subject         = Column(String)
    related_call_id = Column(String, nullable=True, index=True)  # for instant_call dedup
    digest_date     = Column(String, nullable=True, index=True)  # YYYY-MM-DD for digest dedup
    status          = Column(String)                    # 'sent' | 'error'
    error           = Column(Text, nullable=True)
```

### Integration with previous phases

| From | Reused as |
|---|---|
| Phase 1 `brain_calls` table | Source of all calls; `paper_trades.call_id` FK references it |
| Phase 1 `active_theses` REVERSE flow | When the brain emits a REVERSE call, ledger closes any matching open `paper_trade` for that ticker with `exit_reason='closed_reverse'` |
| Phase 2 `src/scheduler/scheduler.py:start()` | Extended with 3 more jobs |
| Phase 2 `SchedulerJobRun` table | Reused for run history of new jobs |
| Phase 2 `BrainCall.sector` / `BrainCall.tier_depth` / `BrainCall.tier_conflict` | Source for trade tagging |
| `yfinance` (transitively from Phase 1's market_data_service) | Daily close prices for MTM |

**Phase 1 + 2 code is untouched** except for adding 2 tables and registering 3 jobs in `scheduler.start()`.

### Configuration (in `.env`)

```bash
GMAIL_SENDER_EMAIL=praful.batman17@gmail.com
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx       # 16-char Gmail app password
EMAIL_RECIPIENT=praful.kumar1710@gmail.com
LEDGER_PATH=./ledger.xlsx                    # optional; defaults to ./ledger.xlsx
LEDGER_STARTING_CAPITAL_INR=1000000          # optional; defaults to 10L
LEDGER_TRADE_SIZE_INR=10000                  # optional; defaults to ₹10K
INSTANT_EMAIL_MIN_CONVICTION=0.75            # optional; defaults to 0.75
```

---

## Email content

### Instant call email

**Subject template:** `[BRAIN] T1/Confirmed BUY IGL.NS · 0.85 conv · Energy`

**Body** (HTML, Gmail-friendly inline-styled, with plain-text fallback in multipart):

- Header bar: green for BUY, red for SELL, orange for REVERSE
- Tier / Confirmed / Conviction badges
- Entry / Stop / Target / Time-horizon block
- Reasoning paragraph
- Ripple chain (event → tier-1 → tier-2 …)
- Snapshot at call time (fund / tech scores, RSI, MACD, trend)
- Source articles with links
- Footer: call_id

### Daily digest email

**Subject template:** `[BRAIN] Daily digest · 2026-04-26 · 14 calls · 3 closed · P&L +₹2,840`

**Body sections (HTML + plain-text fallback):**

1. **Today at a glance** — call count by direction, trades opened, trades closed, today's realized P&L, unrealized on opens, current portfolio equity, cumulative return
2. **Calls by cell (today)** — the 3×3 grid, count per cell
3. **Tier 1 / Confirmed** — full detail of every Tier 1 call today (typically 1-5 lines)
4. **Tier 2 / Lateral** — collapsed summary (count + link to full ledger)
5. **Tier 3 / Speculative** — collapsed summary
6. **Closed today** — every closed trade: entry → exit, P&L %, P&L ₹, exit reason
7. **Cumulative stats** — overall win rate, best cell, worst cell

The "best cell / worst cell" line is the **learning payoff** — the empirical answer to "are some `(tier × conflict)` cells worth keeping and others not."

### Plain-text fallback

Both emails include a plain-text version via `MIMEMultipart('alternative')` so non-HTML clients still get a readable message.

---

## Excel ledger structure

`ledger.xlsx` at project root. Rewritten in full each day after `mark_to_market_job` runs, plus when `instant_emit_job` opens new positions. **Atomic write:** temp file then `os.replace()`.

### Sheet 1: `Open Positions`

One row per open trade, sorted newest first. Columns:

`trade_id` | `call_id` | `ticker` | `direction` | `sector` | `tier` | `conflict` | `generated_by` | `opened_at` | `entry_price` | `quantity` | `notional_inr` | `stop_loss` | `target_price` | `time_horizon_days` | `expires_at` | `current_price` | `unrealized_pnl_inr` | `unrealized_pnl_pct` | `days_open`

### Sheet 2: `Closed Positions`

Same prefix columns as Open Positions, plus:

`closed_at` | `exit_price` | `exit_reason` | `realized_pnl_inr` | `realized_pnl_pct` | `holding_days`

Sorted newest-closed first. **This is the learning corpus.**

### Sheet 3: `Per-Cell Summary`

9 rows for the 3×3 grid + 1 `ALL` aggregate row. Columns:

`cell` | `total_trades` | `open` | `closed` | `wins` | `losses` | `win_rate` | `avg_winner_pct` | `avg_loser_pct` | `expectancy_pct` | `total_realized_inr` | `best_trade_pct` | `worst_trade_pct`

`expectancy_pct = win_rate × avg_winner + (1 − win_rate) × avg_loser`

**Conditional formatting:**
- Green fill on `expectancy_pct > 0`
- Red fill on `expectancy_pct < 0`
- Bold the cell with the highest `expectancy_pct`
- Strikethrough the cell with the lowest `expectancy_pct`

### Sheet 4: `Daily Equity Curve`

One row per day from inception. Columns:

`date` | `realized_pnl_today` | `unrealized_pnl_total` | `cash_inr` | `open_positions_mtm` | `portfolio_equity` | `pct_return_today` | `cumulative_return` | `drawdown_from_peak`

`portfolio_equity = cash_inr + open_positions_mtm`. `cash_inr` starts at ₹10,00,000, decreases by `notional_inr` per opened trade, increases by `notional + realized_pnl` per closed trade.

---

## Error handling & dedup

### Email dedup

- **Instant emails:** before send, query `email_log` for `(email_type='instant_call', related_call_id=X)`. If exists → skip. Makes the job idempotent across retries, restarts, and missed schedules.
- **Daily digest:** dedup by `digest_date` (YYYY-MM-DD). Skip if already sent today.

### SMTP failures

| Failure | Response |
|---|---|
| Network / timeout | Retry once after 5s. On second failure, log to `email_log` with `status='error'` and `related_call_id` set so next run won't retry. |
| `SMTPAuthenticationError` | Don't retry — implies app-password was revoked. Log + surface in `/scheduler/runs?job=instant_emit_job`. |
| `SMTPRecipientsRefused` | Don't retry — recipient is wrong. Log + surface. |

### Excel write failures

- Atomic write: temp file + `os.replace()`.
- `PermissionError` (file locked because Excel has it open with write lock on Windows): log warning, skip this rewrite. Next MTM cycle (24h later) tries again. The DB has all the truth — Excel is a presentation layer, so a missed rewrite is cosmetic.
- Disk full: same handling — log + skip.

### MTM failures (per-ticker)

- **Ticker delisted / no data:** log warning, leave `current_price` and `unrealized_pnl_inr` unchanged from previous MTM. After **3 consecutive failures**, mark `status='closed_data_lost'` with `exit_price=last_known_price`.
- **yfinance throttle:** retry once with 5s backoff; if still failing, skip this ticker for today.
- **Per-ticker exception:** caught, logged, next ticker. Never fails the whole job.

### Trade-open atomicity

`instant_emit_job` does up to two writes per new call:
1. Insert `paper_trades` row (always)
2. Insert `email_log` row (only for instant-criteria calls)

Wrapped in a single transaction. On rollback, the call has no `paper_trade` row → next run picks it up.

`paper_trades.call_id` is `UNIQUE` to enforce one-trade-per-call (idempotency on retries).

### Job ordering

`mark_to_market_job` (15:35 IST) **must** finish before `daily_digest_job` (16:30 IST) — the digest reports today's closes, so closes must be persisted first. The 55-min gap is plenty (MTM over 50 open positions completes in < 30s).

If MTM somehow takes > 55 min: the digest still runs and reports whatever closes did persist. Not ideal but not broken.

---

## Testing strategy

### `tests/unit/`

- **`test_email_sender.py`** — `unittest.mock` patches `smtplib.SMTP`. Verify multipart structure, subject formatting, recipient resolution from env, dedup against `email_log`.
- **`test_email_templates.py`** — Snapshot tests for instant-call HTML and digest HTML. Verify HTML escaping (no XSS from reasoning text), plain-text fallback present, color codes match direction.
- **`test_ledger.py`** — `PaperTradeLedger` open/close/MTM logic in isolation. P&L math (BUY vs SELL flip; fixed sizing). Exit-trigger evaluation table-driven over `(direction × current_vs_stop × current_vs_target × time_expired)`.
- **`test_ledger_writer.py`** — openpyxl writes to `tmp_path`. Verify all 4 sheets present, column counts match spec, atomic temp-file pattern (write then rename).
- **`test_price_fetcher.py`** — yfinance mocked via `respx` or `unittest.mock`. Cache hit/miss, throttle handling, missing-data handling.
- **`test_phase3_jobs.py`** — Each of the 3 new jobs in isolation with mocks; verify dedup, idempotency, error capture, `SchedulerJobRun` row creation.

### `tests/integration/`

- **`test_phase3_e2e.py`** — Seed a `brain_call` matching instant criteria → run `instant_emit_job` → assert: pseudo-trade row created, instant email logged. Then simulate price hitting target → run `mark_to_market_job` → assert: position closed with `exit_reason='closed_target'`, ledger written.
- **`test_phase3_digest_e2e.py`** — Seed a day's worth of calls + closes → run `daily_digest_job` → assert: HTML body contains expected sections, `email_log` row created with `digest_date=today`.
- **`test_phase3_dedup_e2e.py`** — Run `instant_emit_job` twice on same call → assert: only one paper-trade, only one email_log entry.

### `tests/cost/`

No new cost regression — Phase 3 makes zero LLM calls (it's purely email + DB + Excel).

### Out of scope for tests

- **Real Gmail SMTP integration** — covered by the one-off smoke test we already ran. Won't repeat in CI.
- **Excel rendering across Excel versions** — trust openpyxl.
- **Email rendering across email clients** — Gmail-tested manually after first deploy; we don't run a multi-client visual regression suite.

---

## Verification (end-to-end)

After implementation, verify Phase 3 is complete:

```bash
# 1. All test layers green
pytest tests/unit/ tests/integration/ -v

# 2. Boot the API; scheduler starts (now with 7 jobs)
uvicorn src.main:app
curl http://localhost:8000/scheduler/status
# Expect: 7 jobs registered with IST next_run timestamps

# 3. Manually trigger an instant emit cycle (after seeding a high-conviction Tier-1 call):
#    Use a hidden debug endpoint or just wait for the 5-min schedule.
#    Watch your inbox at praful.kumar1710@gmail.com.

# 4. Manually trigger MTM:
#    Same — either debug endpoint or wait for 15:35 IST.
#    Verify ledger.xlsx is updated. Open it in Excel.

# 5. Manually trigger daily digest:
#    Same. Watch inbox for the digest email.
#    Verify it contains all today's calls + closes + per-cell stats.

# 6. Inspect the data
sqlite3 test.db "SELECT trade_id, ticker, status, realized_pnl_inr FROM paper_trades ORDER BY opened_at DESC LIMIT 20;"
sqlite3 test.db "SELECT id, email_type, status, sent_at FROM email_log ORDER BY sent_at DESC LIMIT 10;"
```

### Definition of done for Phase 3

- All test layers green.
- `uvicorn src.main:app` boots; `/scheduler/status` shows **7 jobs** (Phase 2's 4 + Phase 3's 3).
- A Tier-1 / Confirmed / conviction≥0.75 brain call produces an instant email within 5 min.
- The mark-to-market job updates `ledger.xlsx` daily.
- The daily digest email arrives at 16:30 IST with per-cell stats.
- Re-running `instant_emit_job` on the same call is a no-op (no duplicate emails, no duplicate trades).

---

## Out of scope (deferred to later phases)

- **Derivatives + mutual fund data** (Phase 4) — paper trades for those asset classes use whatever sizing makes sense for derivatives (delta-adjusted, not flat ₹10K). Not yet.
- **Frontend React UI** — will eventually consume `paper_trades`, `email_log`, and stream a live dashboard. Not yet.
- **Real-money execution** — explicitly out of scope. Forever.
- **Multi-recipient email lists, distribution groups** — single recipient for v1.
- **Email snooze / muting / preferences UI** — not yet (frontend phase).
- **Backtesting on historical data** — separate workstream.
- **P&L charting / equity curve graph in email** — text only for v1; user can plot the equity-curve sheet manually if they want a chart.
- **Slippage modelling, commission, taxes** — paper trading is theoretical; no real-execution friction modelled.
- **Multi-currency** — INR only.
- **Pessimistic execution (gap-through-stops)** — deferred to v2 of the ledger if we find optimistic execution gives misleading per-cell stats.
