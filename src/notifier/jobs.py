"""
The 3 Phase 3 scheduler jobs.

Each opens its own DB session and writes a SchedulerJobRun row. Per-item
failures inside a job are caught and logged so one bad call/trade doesn't
poison the whole run.
"""
import logging
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from uuid import uuid4

from src.analysis.position_snapshot import capture_snapshot
from src.brain.per_asset_validator import get_snapshot
from src.brain.position_analyser import compare_thesis
from src.brain.rate_limiter import BrainRateLimitedError
from src.data.database import (
    BrainCall, EmailLog, PaperTrade, SessionLocal, SchedulerJobRun,
    TokenUsageLog, TradeProposal,
)
from src.notifier.email_sender import (
    send_html_email, send_email_with_attachment, send_html_email_with_image,
    PORTFOLIO_IMAGE_CID,
)
from src.notifier.token_usage_report_writer import write_token_usage_report
from src.notifier.email_templates import (
    render_instant_call_email, render_daily_digest_email,
    render_thesis_reeval_email,
)
from src.notifier.ledger import PaperTradeLedger
from src.notifier.ledger_writer import write_ledger_workbook
from src.notifier.price_fetcher import get_close_price
from src.notifier.trade_guard import flush_rejections
from src.options.chain_fetcher import get_option_premium, get_option_snapshot
from src.options.ledger_helpers import evaluate_exit_option
from src.options.proposals import create_proposal


logger = logging.getLogger(__name__)


INSTANT_EMAIL_MIN_CONVICTION = float(
    os.getenv("INSTANT_EMAIL_MIN_CONVICTION", "0.75")
)
# Soft-notify path: T1 News-only signals where the brain is confident but the
# decision_agent's technicals don't agree. User opted in 2026-04-29 after
# noticing high-conviction calls (e.g. MCX_CRUDE BUY 0.80 from UAE/OPEC+ news)
# were going silent because they didn't meet the strict Confirmed bar.
INSTANT_EMAIL_SOFT_MIN_CONVICTION = float(
    os.getenv("INSTANT_EMAIL_SOFT_MIN_CONVICTION", "0.80")
)

LEDGER_PATH = os.getenv("LEDGER_PATH", "./ledger.xlsx")

# thesis_reeval discipline (let trades breathe — see the performance report):
# don't re-evaluate a trade until it has been held MIN_HOLD hours (avoids
# churning positions out within the first day on intraday noise), and don't
# auto-open the opposite trade on a REVERSE verdict — that both churns and
# bypasses the human approval gate. When reverse is disallowed, a REVERSE
# verdict simply exits the position; the brain can re-propose the opposite
# side for the user to approve.
THESIS_REEVAL_MIN_HOLD_HOURS = float(
    os.getenv("THESIS_REEVAL_MIN_HOLD_HOURS", "24")
)
THESIS_REEVAL_ALLOW_REVERSE = os.getenv("THESIS_REEVAL_ALLOW_REVERSE", "0") == "1"

# Market-regime filter: suppress new BUY (long) proposals when NIFTY is below
# its moving-average trend. Longs were the entire paper loss; shorts were flat.
# SELL/REVERSE are unaffected. Fails OPEN if the regime can't be determined.
REGIME_FILTER_ENABLED = os.getenv("ENABLE_REGIME_FILTER", "1") == "1"

# News-staleness gate: refuse to trade a call whose source article is older
# than this many hours. `news_poll` runs 24/7, so calls accumulate overnight
# and were being acted on at the next open — by which time the gap had already
# priced the story in. In the ledger, calls entered on news >=6h old carried
# -8,184 across 127 trades, while calls on fresher news were near flat.
#
# The age distribution is bimodal (p50 = 0.8h, p75 = 16.9h), so 6h separates
# "reacting to news" from "reacting to yesterday" without much in between.
# Fails OPEN on a missing timestamp — unknown age is not evidence of
# staleness. Set MAX_NEWS_AGE_HOURS=0 to disable.
MAX_NEWS_AGE_HOURS = float(os.getenv("MAX_NEWS_AGE_HOURS", "6"))

# Selectivity: only propose trades from these conflict buckets. Default is
# Confirmed-only — in the paper history News-only and Conflicted signals were
# ~72% of trades and net-negative. We deliberately do NOT gate on conviction:
# the report showed higher-conviction trades did *worse* (the score is noise
# until recalibrated), so a conviction gate would filter the wrong way.
PROPOSE_CONFLICT_BUCKETS = {
    b.strip()
    for b in os.getenv("PROPOSE_CONFLICT_BUCKETS", "Confirmed").split(",")
    if b.strip()
}

# Hands-off paper validation: when set, auto_approve_job approves pending
# proposals into paper trades (no human clicks), still respecting the global
# open-trade cap and every risk filter. Default OFF — the manual approval gate
# is the norm; flip this on to accumulate a track record for the scorecard.
AUTO_APPROVE_PROPOSALS = os.getenv("AUTO_APPROVE_PROPOSALS", "0") == "1"


def _is_instant_criteria(call: BrainCall) -> bool:
    return ((call.asset_class or "equity") == "equity"
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_EMAIL_MIN_CONVICTION)


def _is_stale_news(call: BrainCall) -> bool:
    """True when the call's source news is too old to still be tradeable.

    Fails open: a call with no timestamp has unknown age, which is not the
    same as being stale, and dropping it would silently lose signals whenever
    the brain omits the field.
    """
    if MAX_NEWS_AGE_HOURS <= 0 or call.timestamp is None:
        return False
    age_hours = (datetime.utcnow() - call.timestamp).total_seconds() / 3600.0
    return age_hours > MAX_NEWS_AGE_HOURS


def _is_soft_notify_criteria(call: BrainCall) -> bool:
    """Tier-1 News-only signals above the soft threshold.

    Mutually exclusive with _is_instant_criteria (Confirmed vs News-only).
    No asset_class filter — commodity/MCX signals also flow here so the user
    sees the brain's view even when the paper-trade pipeline can't price them.
    """
    return (call.tier_depth == 1
            and call.tier_conflict == "News-only"
            and (call.conviction or 0.0) >= INSTANT_EMAIL_SOFT_MIN_CONVICTION)


def _already_emailed(db, call_id: str) -> bool:
    return db.query(EmailLog).filter_by(
        email_type="instant_call", related_call_id=call_id, status="sent",
    ).first() is not None


def _already_soft_emailed(db, call_id: str) -> bool:
    return db.query(EmailLog).filter_by(
        email_type="soft_call", related_call_id=call_id, status="sent",
    ).first() is not None


# Per-signal "I am buying X" emails. Switched OFF at the user's request on
# 2026-08-03 — the 2-hourly portfolio_snapshot_job replaced them as the way to
# follow the book. The code below is intact rather than deleted: flip this to
# True (or set ENABLE_INSTANT_CALL_EMAILS=1) to get them back.
INSTANT_CALL_EMAILS_ENABLED = os.getenv("ENABLE_INSTANT_CALL_EMAILS", "0") == "1"


def instant_emit_job(mcx_only: bool = False):
    """
    For new BrainCalls without a pending proposal or an open trade:
      1. Fetch current price for the ticker
      2. Create a pending TradeProposal (approval, not this job, opens the trade)
      3. If the call is REVERSE, close any open opposite-direction trade on the ticker
      4. If the call meets instant criteria, send instant email + log it

    When mcx_only=True, restrict the candidate set to MCX_* tickers only.
    Wired up as a second cron (`instant_emit_mcx`) covering 16-23 IST so the
    MCX evening session gets proposal creation and soft-notify emails without
    extending equity processing past NSE close.
    """
    db = SessionLocal()
    run = SchedulerJobRun(
        job_name="instant_emit_mcx" if mcx_only else "instant_emit")
    db.add(run); db.commit()

    proposed_count = 0
    emails_sent = 0
    soft_emails_sent = 0
    skipped_no_price = 0
    skipped_regime = 0
    skipped_tier = 0
    skipped_stale = 0
    try:
        # Market regime, evaluated once per run (fail-open on None).
        regime_bullish = None
        if REGIME_FILTER_ENABLED:
            from src.analysis.market_regime import market_regime_bullish
            regime_bullish = market_regime_bullish()
        from src.analysis.shadow_signals import record_shadow
        # Find calls that don't yet have a proposal or a paper trade. Once a
        # proposal exists the call is "handled" for good (approve/reject is
        # out of this job's scope — see approval.py). Calls that fail to
        # price (skipped_no_price) stay unhandled and naturally retry next run.
        handled_call_ids = {
            r[0] for r in db.query(TradeProposal.call_id).all()
        } | {
            r[0] for r in db.query(PaperTrade.call_id).all()
        }
        q = db.query(BrainCall).filter(~BrainCall.call_id.in_(handled_call_ids or [""]))
        if mcx_only:
            # `_` is SQL LIKE's single-char wildcard, so a naive 'MCX_%' pattern
            # would also match the equity ticker MCX.NS (Multi Commodity Exchange
            # of India Ltd) — which is an equity that must stay on the 9-15 IST
            # gate. Escape the underscore so only literal MCX_* (futures) match.
            q = q.filter(BrainCall.ticker.like("MCX\\_%", escape="\\"))
        new_calls = q.all()

        ledger = PaperTradeLedger(db)

        for call in new_calls:
            try:
                # Staleness gate FIRST — before the soft-notify email and
                # before pricing. A call riding day-old news is not worth an
                # email, a quote request, or a position. No shadow_signal is
                # recorded: that table already holds 290k unresolved rows and
                # recording one would cost the price fetch we just avoided.
                if _is_stale_news(call):
                    skipped_stale += 1
                    logger.info(
                        "[instant_emit] stale news — skipping %s (%s), "
                        "article age %.1fh > %.1fh",
                        call.ticker, call.call_id,
                        (datetime.utcnow() - call.timestamp).total_seconds() / 3600.0,
                        MAX_NEWS_AGE_HOURS,
                    )
                    continue

                # Soft notify FIRST — fires regardless of whether the trade
                # opens. Decoupled from the trade-lifecycle so the user still
                # sees high-conviction News-only signals when the price layer
                # can't resolve the ticker (MCX/commodity calls today, until
                # task #136 wires Upstox spot pricing).
                if (INSTANT_CALL_EMAILS_ENABLED
                        and _is_soft_notify_criteria(call)
                        and not _already_soft_emailed(db, call.call_id)):
                    try:
                        subject, html, text = render_instant_call_email(
                            call, prefix="[BRAIN-soft]")
                        send_html_email(subject, html, text)
                        db.add(EmailLog(
                            email_type="soft_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject=subject, related_call_id=call.call_id,
                            status="sent",
                        ))
                        db.commit()
                        soft_emails_sent += 1
                    except Exception as e:
                        logger.exception(
                            f"soft email failed for {call.call_id}")
                        db.add(EmailLog(
                            email_type="soft_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject="(failed)", related_call_id=call.call_id,
                            status="error", error=str(e),
                        ))
                        db.commit()

                price = get_close_price(call.ticker)
                if price is None or price <= 0:
                    # Surface the drop in the run summary so MCX/commodity calls
                    # (which yfinance can't price) and any other unresolvable
                    # tickers don't disappear into log files unnoticed.
                    skipped_no_price += 1
                    logger.warning(
                        "[instant_emit] no price for %s (call %s); dropping signal",
                        call.ticker, call.call_id,
                    )
                    continue

                # If REVERSE, close any open BUY/SELL trade on the same ticker.
                # The brain only emits REVERSE when there's a directional thesis to flip.
                if call.direction == "REVERSE":
                    open_to_reverse = (db.query(PaperTrade)
                        .filter_by(ticker=call.ticker, status="open")
                        .filter(PaperTrade.direction != "REVERSE")
                        .all())
                    for opp in open_to_reverse:
                        ledger.close_for_reverse(opp, current_price=price)

                # Selectivity: only propose the allowed conflict buckets
                # (default Confirmed-only). Trade less, higher quality.
                if call.tier_conflict not in PROPOSE_CONFLICT_BUCKETS:
                    skipped_tier += 1
                    record_shadow(
                        db, call_id=call.call_id, ticker=call.ticker,
                        direction=call.direction, skip_reason="tier", price=price,
                        stop=call.stop_loss, target=call.target_price,
                        conflict_bucket=call.tier_conflict,
                        conviction=call.conviction,
                        horizon_days=call.time_horizon_days,
                    )
                    continue

                # Market-regime filter: don't propose new LONGs into a
                # downtrend. Only blocks BUY; SELL/REVERSE pass. Fails open when
                # regime is None (undeterminable).
                if (REGIME_FILTER_ENABLED and call.direction == "BUY"
                        and regime_bullish is False):
                    skipped_regime += 1
                    record_shadow(
                        db, call_id=call.call_id, ticker=call.ticker,
                        direction=call.direction, skip_reason="regime", price=price,
                        stop=call.stop_loss, target=call.target_price,
                        conflict_bucket=call.tier_conflict,
                        conviction=call.conviction,
                        horizon_days=call.time_horizon_days,
                    )
                    logger.info(
                        "[instant_emit] regime bearish — skipping BUY %s (%s)",
                        call.ticker, call.call_id,
                    )
                    continue

                # Allocation-guard cap moved to approval-time (the global
                # MAX_OPEN_TRADES cap in src/options/approval.py is now the
                # primary gate); this job only proposes.
                proposed = create_proposal(db, call, proposed_entry_price=price)
                if proposed is not None:
                    proposed_count += 1

                # Instant email if criteria met
                if (INSTANT_CALL_EMAILS_ENABLED
                        and _is_instant_criteria(call)
                        and not _already_emailed(db, call.call_id)):
                    try:
                        subject, html, text = render_instant_call_email(call)
                        send_html_email(subject, html, text)
                        db.add(EmailLog(
                            email_type="instant_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject=subject, related_call_id=call.call_id,
                            status="sent",
                        ))
                        db.commit()
                        emails_sent += 1
                    except Exception as e:
                        logger.exception(f"instant email failed for {call.call_id}")
                        db.add(EmailLog(
                            email_type="instant_call",
                            recipient=os.getenv("EMAIL_RECIPIENT", ""),
                            subject="(failed)", related_call_id=call.call_id,
                            status="error", error=str(e),
                        ))
                        db.commit()
            except Exception as e:
                logger.exception(f"instant_emit per-call failure {call.call_id}: {e}")

        run.status = "success"
        run.summary = (f"{proposed_count} proposals created, "
                       f"{skipped_tier} skipped_tier, "
                       f"{skipped_stale} skipped_stale, "
                       f"{skipped_regime} skipped_regime, "
                       f"{emails_sent} emails sent, "
                       f"{soft_emails_sent} soft emails sent, "
                       f"{skipped_no_price} no_price")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("instant_emit fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("instant_emit")


def mark_to_market_job():
    """
    For every open paper-trade:
      1. Fetch today's close price for the ticker
      2. Evaluate exit triggers (target / stop / time)
      3. If no trigger, mark unrealized P&L
    Then rewrite the Excel ledger.
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="mark_to_market")
    db.add(run); db.commit()

    closed = 0
    marked = 0
    skipped = 0
    snapshotted = 0
    try:
        ledger = PaperTradeLedger(db)
        open_trades = db.query(PaperTrade).filter_by(status="open").all()

        for trade in open_trades:
            try:
                option_snap = None
                if trade.asset_class == "option":
                    option_snap = get_option_snapshot(
                        trade.option_underlying,
                        trade.option_strike,
                        trade.option_expiry,
                        trade.option_type,
                    )
                    price = option_snap.premium if option_snap is not None else None
                else:
                    price = get_close_price(trade.ticker)

                # Phase-2 research capture. Best-effort, once per day per
                # trade. Deliberately runs before the price-fetch skip below:
                # a trade we cannot price today still has position state
                # (unrealized_pnl_inr / mfe_inr / mae_inr from its last mark)
                # worth recording, and illiquid/halted tickers are exactly
                # the trades whose exit behaviour is most worth studying —
                # skipping them here would quietly bias the eventual
                # backtest toward liquid names. capture_snapshot() skips
                # options itself, so this doesn't start capturing option
                # legs. The position-state fields below reflect the
                # *previous* mark, not this tick's (which hasn't run yet at
                # this point) — that's correct: the row is a daily
                # observation and captured_at records when it was taken.
                # Do not move this after the mark just to make it "current."
                try:
                    if capture_snapshot(db, trade):
                        snapshotted += 1
                except Exception as e:
                    logger.warning(
                        "[mtm] snapshot failed for %s: %s", trade.trade_id, e)

                if price is None or price <= 0:
                    logger.warning(f"no price for {trade.ticker}; skipping")
                    skipped += 1
                    continue
                if trade.asset_class == "option":
                    if option_snap is not None:
                        # Refresh current-tick Greeks/IV/spot for decision audits.
                        trade.current_iv = option_snap.iv
                        trade.current_delta = option_snap.delta
                        trade.current_theta = option_snap.theta
                        trade.current_underlying_spot = option_snap.underlying_spot
                    triggered = evaluate_exit_option(db, trade, current_premium=price)
                else:
                    triggered = ledger.evaluate_exit(trade, current_price=price)
                if triggered:
                    closed += 1
                else:
                    marked += 1
            except Exception as e:
                logger.exception(f"mtm per-trade failure {trade.trade_id}: {e}")
                skipped += 1

        # Rewrite ledger.xlsx (atomic via temp+rename)
        try:
            write_ledger_workbook(db, LEDGER_PATH)
        except PermissionError:
            logger.warning(f"ledger file locked at {LEDGER_PATH}; skipping write")
        except Exception as e:
            logger.exception(f"ledger write failed: {e}")

        run.status = "success"
        run.summary = (f"{closed} closed, {marked} marked, {skipped} skipped, "
                       f"{snapshotted} snapshotted")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("mark_to_market fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def _flip_direction(direction: str) -> str:
    """BUY ↔ SELL flip for thesis reversal. REVERSE input defaults to BUY."""
    if direction == "BUY":
        return "SELL"
    if direction == "SELL":
        return "BUY"
    return "BUY"


def thesis_reeval_job():
    """
    Every 15 min during market hours, re-evaluate the thesis on every open
    equity / MCX paper-trade. One position_analyser LLM call per trade.

    HOLD     -> update BrainCall.conviction with the LLM's new estimate.
    EXIT     -> close trade at current price (reason "closed_thesis_exit").
    REVERSE  -> close trade (reason "closed_reverse"), fabricate a new
                BrainCall in the opposite direction with the snapshot's
                recommended_stop / recommended_target, and open a fresh
                paper-trade against it.

    MF and option trades are skipped — no technicals layer to re-eval against.
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="thesis_reeval")
    db.add(run); db.commit()

    held = 0
    exited = 0
    reversed_ct = 0
    skipped = 0
    errored = 0
    try:
        ledger = PaperTradeLedger(db)
        open_trades = db.query(PaperTrade).filter_by(status="open").all()

        for trade in open_trades:
            try:
                if trade.asset_class == "option":
                    skipped += 1
                    continue

                # Minimum hold — let the trade breathe before re-judging it.
                if trade.opened_at is not None and (
                    datetime.utcnow() - trade.opened_at
                    < timedelta(hours=THESIS_REEVAL_MIN_HOLD_HOURS)
                ):
                    skipped += 1
                    continue

                bc = (db.query(BrainCall)
                        .filter_by(call_id=trade.call_id).first())
                if bc is None:
                    skipped += 1
                    continue

                current_price = get_close_price(trade.ticker)
                if current_price is None or current_price <= 0:
                    skipped += 1
                    continue

                snapshot = get_snapshot(trade.ticker, db)

                bc_data = {
                    "call_id": bc.call_id,
                    "conviction": bc.conviction,
                    "reasoning": bc.reasoning,
                    "ripple_chain_json": bc.ripple_chain_json,
                }
                trade_dict = {
                    "trade_id": trade.trade_id,
                    "call_id": trade.call_id,
                    "ticker": trade.ticker,
                    "direction": trade.direction,
                    "asset_class": trade.asset_class,
                    "entry_price": trade.entry_price,
                    "current_price": current_price,
                    "unrealized_pnl_inr": trade.unrealized_pnl_inr,
                    "notional_inr": trade.notional_inr,
                    "time_horizon_days": trade.time_horizon_days,
                    "tier": trade.tier,
                    "conflict_bucket": trade.conflict_bucket,
                    "stop_loss": trade.stop_loss,
                    "target_price": trade.target_price,
                    "opened_at": trade.opened_at,
                    "option_underlying": trade.option_underlying,
                }

                try:
                    verdict = compare_thesis(bc_data, trade_dict, snapshot)
                except BrainRateLimitedError:
                    skipped += 1
                    continue
                except ValueError as e:
                    logger.warning(
                        "thesis_reeval: bad LLM response for %s: %s",
                        trade.ticker, e,
                    )
                    errored += 1
                    continue

                action = verdict.get("action")
                if action == "HOLD":
                    new_conviction = verdict.get("updated_conviction")
                    if new_conviction is not None:
                        bc.conviction = float(new_conviction)
                        db.commit()
                    held += 1
                elif action == "EXIT":
                    ledger.close_for_thesis_exit(trade, current_price=current_price)
                    _send_reeval_email_safe(
                        db, trade, verdict, action="EXIT", new_trade=None,
                    )
                    exited += 1
                elif action == "REVERSE":
                    if THESIS_REEVAL_ALLOW_REVERSE:
                        ledger.close_for_reverse(trade, current_price=current_price)
                        new_trade = _open_reversal_trade(
                            db, ledger, trade, snapshot, verdict, current_price,
                        )
                        _send_reeval_email_safe(
                            db, trade, verdict, action="REVERSE", new_trade=new_trade,
                        )
                        reversed_ct += 1
                    else:
                        # Noise-averse default: exit the position, but do NOT
                        # auto-open the opposite side — that bypasses the human
                        # approval gate. The brain can re-propose it to the user.
                        ledger.close_for_thesis_exit(trade, current_price=current_price)
                        _send_reeval_email_safe(
                            db, trade, verdict, action="EXIT", new_trade=None,
                        )
                        exited += 1
                else:
                    errored += 1
            except Exception as e:
                logger.exception(
                    f"thesis_reeval per-trade failure {trade.trade_id}: {e}",
                )
                errored += 1

        if exited or reversed_ct:
            try:
                write_ledger_workbook(db, LEDGER_PATH)
            except PermissionError:
                logger.warning(
                    f"ledger file locked at {LEDGER_PATH}; skipping write",
                )
            except Exception as e:
                logger.exception(f"ledger write failed: {e}")

        run.status = "success"
        run.summary = (
            f"{held} hold, {exited} exit, {reversed_ct} reverse, "
            f"{skipped} skipped, {errored} errored"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("thesis_reeval fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("thesis_reeval")


def _open_reversal_trade(db, ledger, old_trade, snapshot, verdict, current_price):
    """Fabricate a flipped-direction BrainCall + open paper-trade against it."""
    new_call_id = uuid4().hex
    horizon = old_trade.time_horizon_days or 5
    new_direction = _flip_direction(old_trade.direction)
    # hour_bucket follows the same convention as call_emitter — UTC hour epoch
    import time as _time
    hour_bucket = int(_time.time() // 3600)
    new_call = BrainCall(
        call_id=new_call_id,
        article_id=f"thesis_reeval:{old_trade.call_id}",
        ticker=old_trade.ticker,
        direction=new_direction,
        entry_price="market",
        entry_window="immediate",
        stop_loss=snapshot.recommended_stop,
        target_price=snapshot.recommended_target,
        time_horizon_days=horizon,
        reasoning=verdict.get("reasoning") or "thesis reversed by re-eval",
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=float(verdict.get("updated_conviction") or 0.5),
        ripple_chain_json="[]",
        source_news_json="[]",
        per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()),
        emit_market_state="open",
        data_freshness="fresh",
        sector=old_trade.sector,
        generated_by="thesis_reeval",
        hour_bucket=hour_bucket,
        asset_class=old_trade.asset_class or "equity",
    )
    db.add(new_call); db.commit()
    return ledger.open_trade(new_call, current_price=current_price)


def _send_reeval_email_safe(db, trade, verdict, *, action, new_trade):
    """Wrap email send in try/except — verdict actions are durable, emails are best-effort."""
    try:
        subject, html, text = render_thesis_reeval_email(
            trade=trade, verdict=verdict, action=action, new_trade=new_trade,
        )
        send_html_email(subject, html, text)
        db.add(EmailLog(
            email_type="thesis_reeval",
            recipient=os.getenv("EMAIL_RECIPIENT", ""),
            subject=subject, related_call_id=trade.call_id,
            status="sent",
        ))
        db.commit()
    except Exception as e:
        logger.exception(f"thesis_reeval email failed for {trade.trade_id}")
        db.add(EmailLog(
            email_type="thesis_reeval",
            recipient=os.getenv("EMAIL_RECIPIENT", ""),
            subject="(failed)", related_call_id=trade.call_id,
            status="error", error=str(e),
        ))
        db.commit()


def _starting_capital_inr() -> float:
    return float(os.getenv("LEDGER_STARTING_CAPITAL_INR", "1000000"))


def daily_digest_job():
    """
    End-of-day digest:
      1. Aggregate today's BrainCalls + today's closes + today's MTM totals
      2. Render the digest email (HTML + text)
      3. Send + log to email_log (dedup by digest_date)
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="daily_digest")
    db.add(run); db.commit()

    try:
        today = date.today()

        # Dedup: skip if already sent today
        existing = (db.query(EmailLog)
                      .filter_by(email_type="daily_digest",
                                 digest_date=today.isoformat(),
                                 status="sent")
                      .first())
        if existing is not None:
            run.status = "success"
            run.summary = "already sent today; skipped"
            return

        # Today's calls (by timestamp date).
        # Timestamps are stored in UTC; derive the UTC date so the filter
        # is consistent regardless of the server's local timezone.
        utc_today = datetime.utcnow().date()
        start_of_day = datetime.combine(utc_today, datetime.min.time())
        end_of_day = datetime.combine(utc_today, datetime.max.time())
        calls_today = (db.query(BrainCall)
                         .filter(BrainCall.timestamp >= start_of_day,
                                 BrainCall.timestamp <= end_of_day)
                         .all())

        # Today's closes
        closed_today = (db.query(PaperTrade)
                          .filter(PaperTrade.closed_at >= start_of_day,
                                  PaperTrade.closed_at <= end_of_day,
                                  PaperTrade.status != "open")
                          .all())

        # Open positions (for portfolio computation)
        open_positions = db.query(PaperTrade).filter_by(status="open").all()

        # Portfolio aggregates
        starting = _starting_capital_inr()
        all_realized = sum(
            (t.realized_pnl_inr or 0)
            for t in db.query(PaperTrade).filter(PaperTrade.status != "open").all()
        )
        unrealized_total = sum((t.unrealized_pnl_inr or 0) for t in open_positions)
        notional_in_open = sum(t.notional_inr for t in open_positions)
        cash = starting + all_realized - notional_in_open
        portfolio_equity = cash + notional_in_open + unrealized_total
        realized_today = sum((t.realized_pnl_inr or 0) for t in closed_today)

        sandbox_stats = None
        if os.getenv("BROKER_MIRROR_ENABLED") == "1":
            from src.data.database import SandboxOrder
            sent_n = (db.query(SandboxOrder)
                        .filter(SandboxOrder.created_at >= start_of_day,
                                SandboxOrder.created_at <= end_of_day,
                                SandboxOrder.status == "sent")
                        .count())
            err_n = (db.query(SandboxOrder)
                        .filter(SandboxOrder.created_at >= start_of_day,
                                SandboxOrder.created_at <= end_of_day,
                                SandboxOrder.status == "error")
                        .count())
            sandbox_stats = {"sent": sent_n, "error": err_n}

        subject, html, text = render_daily_digest_email(
            digest_date=today,
            calls=calls_today,
            closed_trades=closed_today,
            open_positions=open_positions,
            portfolio_equity=portfolio_equity,
            realized_pnl_today=realized_today,
            unrealized_pnl_total=unrealized_total,
            sandbox_mirror_stats=sandbox_stats,
        )

        try:
            send_html_email(subject, html, text)
            db.add(EmailLog(
                email_type="daily_digest",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject, digest_date=today.isoformat(),
                status="sent",
            ))
            db.commit()
        except Exception as e:
            logger.exception(f"daily_digest send failed: {e}")
            db.add(EmailLog(
                email_type="daily_digest",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject, digest_date=today.isoformat(),
                status="error", error=str(e),
            ))
            db.commit()
            raise

        run.status = "success"
        run.summary = (f"sent: {len(calls_today)} calls today, "
                       f"{len(closed_today)} closes, P&L {realized_today:+,.0f} ₹")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("daily_digest fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


TOKEN_REPORT_PATH = os.getenv("TOKEN_REPORT_PATH", "./token_usage_report.xlsx")


def token_usage_report_job():
    """
    Day-end token usage report:
      1. Query TokenUsageLog for today's rows (UTC)
      2. If zero rows, skip
      3. Write 5-sheet Excel report to TOKEN_REPORT_PATH
      4. Send as email attachment (dedup via EmailLog)
      5. Write SchedulerJobRun row
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="token_usage_report")
    db.add(run); db.commit()

    try:
        utc_today = datetime.utcnow().date()
        start_of_day = datetime.combine(utc_today, datetime.min.time())
        end_of_day = datetime.combine(utc_today, datetime.max.time())

        rows = (db.query(TokenUsageLog)
                  .filter(TokenUsageLog.created_at >= start_of_day,
                          TokenUsageLog.created_at <= end_of_day)
                  .order_by(TokenUsageLog.created_at)
                  .all())

        if not rows:
            run.status = "success"
            run.summary = "no token usage rows today; skipped"
            return

        # Dedup: skip if already sent today
        today_str = utc_today.isoformat()
        existing = (db.query(EmailLog)
                      .filter_by(email_type="token_usage_report",
                                 digest_date=today_str,
                                 status="sent")
                      .first())
        if existing:
            run.status = "success"
            run.summary = "already sent today; skipped"
            return

        try:
            write_token_usage_report(rows, TOKEN_REPORT_PATH)
        except PermissionError:
            logger.warning("token report file locked at %s; skipping write", TOKEN_REPORT_PATH)
            run.status = "error"
            run.error = f"PermissionError writing {TOKEN_REPORT_PATH}"
            return

        report_date = utc_today.strftime("%Y-%m-%d")
        attachment_name = f"token_usage_{report_date}.xlsx"
        subject = f"[Token Usage] Daily LLM API Cost Report — {report_date}"
        total_tokens = sum(r.total_tokens for r in rows)
        total_cost = sum(r.cost_usd for r in rows)
        html_body = (
            f"<p>LLM token usage report for {report_date}.</p>"
            f"<p><b>Total calls:</b> {len(rows)}<br>"
            f"<b>Total tokens:</b> {total_tokens:,}<br>"
            f"<b>Estimated cost:</b> ${total_cost:.6f}</p>"
            f"<p>See attached Excel for full breakdown.</p>"
        )
        text_body = (
            f"LLM token usage report for {report_date}.\n"
            f"Total calls: {len(rows)}\n"
            f"Total tokens: {total_tokens:,}\n"
            f"Estimated cost: ${total_cost:.6f}\n"
            f"See attached Excel for full breakdown."
        )

        try:
            send_email_with_attachment(subject, html_body, text_body,
                                       TOKEN_REPORT_PATH, attachment_name)
            db.add(EmailLog(
                email_type="token_usage_report",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject,
                digest_date=today_str,
                status="sent",
            ))
            db.commit()
        except Exception as e:
            logger.exception("token_usage_report email failed")
            db.add(EmailLog(
                email_type="token_usage_report",
                recipient=os.getenv("EMAIL_RECIPIENT", ""),
                subject=subject,
                digest_date=today_str,
                status="error", error=str(e),
            ))
            db.commit()
            raise

        run.status = "success"
        run.summary = (f"{len(rows)} calls, {total_tokens:,} tokens, "
                       f"${total_cost:.6f} cost")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("token_usage_report fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def auto_approve_job():
    """
    When AUTO_APPROVE_PROPOSALS=1, approve every pending proposal into a paper
    trade — hands-off validation. No-op when disabled. Delegates to
    approve_proposal, so the global MAX_OPEN_TRADES cap, fresh-price open, and
    risk-based sizing all still apply. Stops early once the cap is full.
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="auto_approve")
    db.add(run); db.commit()
    approved = 0
    cap_blocked = 0
    failed = 0
    try:
        if not AUTO_APPROVE_PROPOSALS:
            run.status = "success"
            run.summary = "disabled (AUTO_APPROVE_PROPOSALS!=1)"
            return

        from src.options.approval import approve_proposal
        from src.options.proposals import list_pending

        for proposal in list_pending(db):
            res = approve_proposal(db, proposal.proposal_id)
            if res.ok:
                approved += 1
            elif "cap" in res.reason.lower():
                cap_blocked += 1
                break  # no free slots — stop for this run
            else:
                failed += 1

        run.status = "success"
        run.summary = (
            f"{approved} auto-approved, {cap_blocked} cap-blocked, {failed} failed"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("auto_approve fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


def performance_report_job():
    """
    Weekly: build the ledger performance & attribution report and email it.

    Reads all closed PaperTrades, computes win-rate / expectancy / profit
    factor / drawdown / NIFTY benchmark broken down by signal source,
    conviction, sector, and exit reason, and mails the scorecard so the edge
    (or lack of one) is visible without opening a shell.
    """
    from src.analysis.performance_report import build_report, render_html, render_text
    from src.analysis.shadow_signals import resolve_pending_shadows

    db = SessionLocal()
    run = SchedulerJobRun(job_name="performance_report")
    db.add(run); db.commit()
    try:
        # Resolve any ripe filtered-out signals so the report can show whether
        # the filters are helping. Best-effort — never blocks the report.
        try:
            resolve_pending_shadows(db)
        except Exception as e:
            logger.warning("shadow resolution failed: %s", e)
        report = build_report(db)
        html = render_html(report)
        text = render_text(report)
        o = report.overall
        subject = (
            f"[PERF] {o.n} trades | exp Rs {o.expectancy:,.0f}/trade | "
            f"PF {o.profit_factor:.2f} | ret {o.total_return_pct:.1f}%"
        )
        send_html_email(subject, html, text)
        db.add(EmailLog(
            email_type="performance_report",
            recipient=os.getenv("EMAIL_RECIPIENT", ""),
            subject=subject, status="sent",
        ))
        run.status = "success"
        run.summary = (
            f"{o.n} closed trades, expectancy Rs {o.expectancy:,.0f}/trade, "
            f"PF {o.profit_factor:.2f}"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("performance_report fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()


# --------------------------------------------------------------------------- #
# portfolio_snapshot_job — 2-hourly dashboard screenshot by email
# --------------------------------------------------------------------------- #

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

# Generous ceiling: a cold Vite dev-server start plus chromium launch plus the
# page's own settle time. Anything past this is a hang, and we kill it rather
# than let a browser wedge the scheduler.
SCREENSHOT_TIMEOUT_SEC = 120


def _run_screenshot_subprocess(url: str, out_path: str) -> bool:
    """
    Capture the dashboard in a separate process. Returns True on success.

    Isolated deliberately: Playwright's sync API cannot run in a thread that
    owns an asyncio loop, and this job runs inside the live trading server.
    A subprocess also means a browser crash or memory leak can't reach the
    scheduler. Never raises.
    """
    import subprocess
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "src.notifier.screenshot", url, out_path],
            capture_output=True, text=True, timeout=SCREENSHOT_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        logger.error("[portfolio_snapshot] capture timed out after %ss",
                     SCREENSHOT_TIMEOUT_SEC)
        return False
    except Exception as e:
        logger.error("[portfolio_snapshot] could not run capture: %s", e)
        return False

    if proc.returncode != 0:
        logger.error("[portfolio_snapshot] capture failed rc=%s: %s",
                     proc.returncode, (proc.stderr or "").strip()[:400])
        return False
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        logger.error("[portfolio_snapshot] capture produced no image")
        return False
    return True


def _portfolio_summary(db) -> dict:
    """Equity / today's P&L / open count, mirroring the daily digest's maths."""
    open_positions = db.query(PaperTrade).filter_by(status="open").all()
    closed = db.query(PaperTrade).filter(PaperTrade.status != "open").all()

    all_realized = sum((t.realized_pnl_inr or 0) for t in closed)
    unrealized_total = sum((t.unrealized_pnl_inr or 0) for t in open_positions)
    notional_in_open = sum((t.notional_inr or 0) for t in open_positions)
    cash = _starting_capital_inr() + all_realized - notional_in_open

    today = datetime.utcnow().date()
    realized_today = sum(
        (t.realized_pnl_inr or 0) for t in closed
        if t.closed_at is not None and t.closed_at.date() == today
    )
    return {
        "equity": cash + notional_in_open + unrealized_total,
        "realized_today": realized_today,
        "unrealized": unrealized_total,
        "open_n": len(open_positions),
    }


def _render_snapshot_email(summary: dict) -> tuple[str, str, str]:
    """(subject, html, text). The summary line must stand alone — some
    clients block images by default."""
    stamp = datetime.now().strftime("%d-%b %H:%M")
    today_pnl = summary["realized_today"] + summary["unrealized"]
    subject = (f"[PORTFOLIO] {stamp} | equity Rs {summary['equity']:,.0f} | "
               f"today {today_pnl:+,.0f}")
    line = (f"Equity Rs {summary['equity']:,.0f}  |  "
            f"Today {today_pnl:+,.0f}  |  "
            f"{summary['open_n']} open positions")
    text = f"{line}\n\n(Screenshot of the portfolio dashboard is attached.)"
    html = (
        f'<div style="font-family:system-ui,sans-serif">'
        f'<p style="font-size:15px;margin:0 0 12px">{line}</p>'
        f'<img src="cid:{PORTFOLIO_IMAGE_CID}" '
        f'style="max-width:100%;border-radius:8px" alt="portfolio">'
        f'</div>'
    )
    return subject, html, text


def portfolio_snapshot_job():
    """
    Every 2 hours: screenshot the portfolio dashboard and email it.

    Best-effort throughout. A dead frontend, a browser failure or an SMTP
    outage must never disturb the trading scheduler, so every path is caught
    and recorded on the SchedulerJobRun row instead of raising.
    """
    db = SessionLocal()
    run = SchedulerJobRun(job_name="portfolio_snapshot")
    db.add(run); db.commit()

    fd, png_path = tempfile.mkstemp(suffix=".png", prefix="portfolio-")
    os.close(fd)

    try:
        if not _run_screenshot_subprocess(FRONTEND_URL, png_path):
            run.status = "error"
            run.summary = f"screenshot capture failed for {FRONTEND_URL}"
            return

        summary = _portfolio_summary(db)
        subject, html, text = _render_snapshot_email(summary)

        try:
            send_html_email_with_image(subject, html, text, png_path)
        except Exception as e:
            run.status = "error"
            run.error = str(e)
            logger.exception("[portfolio_snapshot] email failed")
            return

        db.add(EmailLog(
            email_type="portfolio_snapshot",
            recipient=os.getenv("EMAIL_RECIPIENT", ""),
            subject=subject, status="sent",
        ))
        run.status = "success"
        run.summary = (f"equity Rs {summary['equity']:,.0f}, "
                       f"{summary['open_n']} open")
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("[portfolio_snapshot] fatal error")
    finally:
        try:
            if os.path.exists(png_path):
                os.remove(png_path)
        except OSError as e:
            logger.warning("[portfolio_snapshot] temp cleanup failed: %s", e)
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
