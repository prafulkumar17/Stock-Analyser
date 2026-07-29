"""
commodity_option_emit_job — every 5 min.
commodity_proactive_job — first Monday of each month at 09:30 IST.

Translates high-conviction MCX_GOLD / MCX_CRUDE BrainCalls into commodity
option position PROPOSALS (Goldm / Crudeoilm minis), and proposes monthly
straddles on each commodity on the first Monday of the month. Approval
(src/options/approval.py) is what actually opens a leg as a PaperTrade, at a
fresh premium and the MCX evening-session (23:30 IST) expiry.

Mirrors src/options/translation_job.py and src/options/proactive_job.py
but with commodity-specific specs and the brain-emits-the-underlying
shortcut (no "translation" — the source call already names the commodity).
"""
import logging
import time
from datetime import datetime, date, timedelta
from typing import Optional
from uuid import uuid4

from src.data.database import (
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun, TradeProposal,
)
from src.options.chain_fetcher import (
    get_underlying_spot, get_option_premium, get_option_snapshot,
    OptionSnapshot,
)
from src.options.strike_picker import (
    pick_atm_strike, pick_expiry, strike_interval_for,
)
from src.options.ledger_helpers import OPTION_LOTS_PER_TRADE
from src.options.atr import atr_pct_for_underlying
from src.options.levels import (
    compute_option_levels, validate_option_leg,
)
from src.options.proposals import create_proposal
from src.ledger.allocation_guard import can_open
from src.notifier.trade_guard import flush_rejections


logger = logging.getLogger(__name__)


CONVICTION_THRESHOLD = 0.75


COMMODITY_SPECS: dict[str, dict] = {
    "MCX_GOLD":     {"upstox_underlying": "MCX_GOLDM",     "lot_size": 100, "strike_interval": 100},
    "MCX_CRUDEOIL": {"upstox_underlying": "MCX_CRUDEOILM", "lot_size": 10,  "strike_interval": 10},
}


def _is_high_conviction_commodity(call: BrainCall) -> bool:
    return (call.ticker in COMMODITY_SPECS
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= CONVICTION_THRESHOLD)


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    """True if this exact contract already has an open trade OR a pending
    proposal awaiting approval — either way a duplicate would be redundant.

    Proposals no longer auto-open a PaperTrade (Task C4), so the open-trade
    check alone would let the same contract get re-proposed every run until
    someone approves/rejects it; the pending-proposal check restores the
    original cooldown/dedup guarantee.
    """
    if db.query(PaperTrade).filter_by(
        option_underlying=underlying,
        option_strike=strike,
        option_expiry=expiry,
        option_type=option_type,
        status="open",
    ).first() is not None:
        return True
    pending_ids = [c[0] for c in db.query(BrainCall.call_id).filter_by(
        option_underlying=underlying, option_strike=strike,
        option_expiry=expiry, option_type=option_type, asset_class="option",
    ).all()]
    if not pending_ids:
        return False
    return db.query(TradeProposal).filter(
        TradeProposal.call_id.in_(pending_ids),
        TradeProposal.status == "pending",
    ).first() is not None


def _already_emitted(db, source_call_id: str) -> bool:
    return db.query(BrainCall).filter_by(
        article_id=f"option-commodity-{source_call_id}",
        asset_class="option",
    ).first() is not None


def _last_success_timestamp(db) -> Optional[datetime]:
    last = (db.query(SchedulerJobRun)
              .filter_by(job_name="commodity_emit", status="success")
              .order_by(SchedulerJobRun.finished_at.desc())
              .first())
    return last.finished_at if last and last.finished_at else None


def commodity_option_emit_job():
    """Open commodity options for high-conviction MCX_* BrainCalls."""
    db = SessionLocal()
    since = _last_success_timestamp(db) or (datetime.utcnow() - timedelta(hours=1))
    run = SchedulerJobRun(job_name="commodity_emit")
    db.add(run); db.commit()

    emitted = 0
    skipped_low_conv = 0
    skipped_already = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_cap = 0

    try:
        # Only consider source calls from the brain (asset_class='equity'),
        # never option-class BrainCalls — including the ones this job emits.
        candidates = (db.query(BrainCall)
                        .filter(BrainCall.asset_class == "equity",
                                BrainCall.timestamp >= since)
                        .all())
        today = date.today()

        for call in candidates:
            try:
                if not _is_high_conviction_commodity(call):
                    skipped_low_conv += 1
                    continue
                if _already_emitted(db, call.call_id):
                    skipped_already += 1
                    continue

                spec = COMMODITY_SPECS[call.ticker]
                underlying = spec["upstox_underlying"]
                lot_size = spec["lot_size"]

                spot = get_underlying_spot(underlying)
                if spot is None:
                    skipped_no_quote += 1
                    continue
                expiry = pick_expiry(underlying, call.time_horizon_days or 5, today)
                if expiry is None:
                    skipped_no_quote += 1
                    continue
                strike = pick_atm_strike(underlying, spot)
                option_type = "CE" if call.direction == "BUY" else "PE"

                if _has_open_option(db, underlying, strike, expiry, option_type):
                    skipped_cooldown += 1
                    continue

                snapshot = get_option_snapshot(underlying, strike, expiry, option_type)
                reason = validate_option_leg(
                    snapshot, strike=float(strike), option_type=option_type,
                    reference_spot=spot,
                    strike_interval=strike_interval_for(underlying),
                    expiry=expiry, today=today,
                )
                if reason is not None:
                    skipped_no_quote += 1
                    logger.info(
                        "[commodity_emit] untradeable leg %s %s %s — %s",
                        underlying, strike, option_type, reason,
                    )
                    continue
                premium = snapshot.premium

                # Allocation guard — option notional = premium * lot_size * lots
                if not can_open(db, asset_class="option",
                                notional=premium * lot_size * OPTION_LOTS_PER_TRADE):
                    skipped_cap += 1
                    logger.info(
                        "[commodity_emit] option cap exceeded; skipping %s",
                        call.call_id,
                    )
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
                levels = compute_option_levels(
                    entry=premium,
                    delta=snapshot.delta,
                    underlying_atr_pct=atr_pct_for_underlying(underlying),
                    underlying_spot=snapshot.underlying_spot,
                )
                if levels is None:
                    skipped_no_quote += 1
                    continue
                opt_stop, opt_target = levels
                option_call = BrainCall(
                    call_id=uuid4().hex,
                    article_id=f"option-commodity-{call.call_id}",
                    ticker=synthetic_id,
                    direction="BUY",
                    entry_price=f"premium {premium:.2f}",
                    entry_window="now",
                    stop_loss=opt_stop,
                    target_price=opt_target,
                    time_horizon_days=(expiry - today).days,
                    reasoning=(f"Commodity option emit for {call.ticker} {call.direction} "
                               f"({call.tier_conflict}, conv {call.conviction:.2f})"),
                    tier_depth=1,
                    tier_conflict="Confirmed",
                    conviction=call.conviction,
                    ripple_chain_json="[]",
                    source_news_json="[]",
                    per_asset_snapshot_json="{}",
                    thesis_id=uuid4().hex,
                    emit_market_state=call.emit_market_state,
                    data_freshness="fresh",
                    sector=call.sector,
                    generated_by="commodity_emit",
                    hour_bucket=int(time.time() // 3600),
                    asset_class="option",
                    option_underlying=underlying,
                    option_type=option_type,
                    option_strike=float(strike),
                    option_expiry=expiry,
                    option_lot_size=lot_size,
                    option_lots=OPTION_LOTS_PER_TRADE,
                    straddle_id=None,
                )
                db.add(option_call)
                try:
                    # create_proposal commits internally, atomically committing
                    # BOTH the BrainCall add and the TradeProposal insert.
                    # Approval (src/options/approval.py) is what actually opens
                    # the trade — at a fresh premium, not this one.
                    summary = (f"{option_call.option_underlying} "
                               f"{option_call.option_strike} {option_call.option_type} "
                               f"{option_call.option_expiry:%d-%b}")
                    proposal = create_proposal(
                        db, option_call, proposed_entry_price=premium,
                        instrument_summary=summary, segment="MCX",
                    )
                    if proposal is None:
                        continue
                    emitted += 1
                except Exception:
                    db.rollback()
                    raise
            except Exception as e:
                logger.exception(f"commodity emit failed for {call.call_id}: {e}")

        run.status = "success"
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already} already, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote, "
            f"{skipped_cap} cap_exceeded"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("commodity_emit fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("commodity_option_emit")


def _monthly_expiry(underlying: str, today: date) -> Optional[date]:
    """
    Pick this month's monthly expiry if it has >7 days of buffer; else next month's.
    Falls back to the longest available expiry if neither matches.

    For MCX commodities, 'monthly expiry' = the only expiry in a given calendar
    month (Goldm typically expires on the 5th, Crudeoilm on the 19th-ish).
    """
    from src.options.chain_fetcher import get_available_expiries
    available = get_available_expiries(underlying)
    if not available:
        return None
    cutoff = today + timedelta(days=7)
    this_month = [e for e in available if e.year == today.year and e.month == today.month]
    if this_month:
        latest_this_month = max(this_month)
        if latest_this_month >= cutoff:
            return latest_this_month
    next_year = today.year + (1 if today.month == 12 else 0)
    next_month_num = 1 if today.month == 12 else today.month + 1
    next_month = [e for e in available if e.year == next_year and e.month == next_month_num]
    if next_month:
        return max(next_month)
    return available[-1]


def _emit_proactive_leg(db, *, source_ticker, underlying, strike, expiry,
                        option_type, premium, lot_size, straddle_id,
                        snapshot: OptionSnapshot = None) -> bool:
    """Create BrainCall + TradeProposal for one leg of a commodity straddle
    (atomic). Approval (src/options/approval.py) is what actually opens the
    trade, at a fresh premium — not this job.

    Returns True if the leg was proposed, False if it was skipped because the
    snapshot couldn't support real stop/target levels."""
    synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                    f"{expiry.isoformat()}")
    today = date.today()
    levels = compute_option_levels(
        entry=premium,
        delta=snapshot.delta if snapshot is not None else None,
        underlying_atr_pct=atr_pct_for_underlying(underlying),
        underlying_spot=snapshot.underlying_spot if snapshot is not None else None,
    )
    if levels is None:
        logger.info(
            "[commodity_proactive] no Greek-based levels for %s %s %s; skipping leg",
            underlying, strike, option_type,
        )
        return False
    opt_stop, opt_target = levels
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"option-commodity-proactive-{straddle_id}-{option_type}",
        ticker=synthetic_id,
        direction="BUY",
        entry_price=f"premium {premium:.2f}",
        entry_window="market open",
        stop_loss=opt_stop, target_price=opt_target,
        time_horizon_days=(expiry - today).days,
        reasoning=(f"Proactive monthly straddle: {underlying} {strike} "
                   f"{option_type} expiring {expiry.isoformat()} "
                   f"(source commodity {source_ticker})."),
        tier_depth=1, tier_conflict="Confirmed", conviction=0.6,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector="Commodities", generated_by="commodity_proactive",
        hour_bucket=int(time.time() // 3600),
        asset_class="option",
        option_underlying=underlying,
        option_type=option_type,
        option_strike=float(strike),
        option_expiry=expiry,
        option_lot_size=lot_size,
        option_lots=OPTION_LOTS_PER_TRADE,
        straddle_id=straddle_id,
    )
    db.add(bc)
    try:
        # create_proposal commits internally, atomically committing BOTH the
        # BrainCall add and the TradeProposal insert.
        summary = f"{underlying} {strike} {option_type} {expiry:%d-%b}"
        create_proposal(db, bc, proposed_entry_price=premium,
                        instrument_summary=summary, segment="MCX")
    except Exception:
        db.rollback()
        raise
    return True


def commodity_proactive_job():
    """Open monthly ATM straddles on Goldm and Crudeoilm."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="commodity_proactive")
    db.add(run); db.commit()
    summaries: list[str] = []
    today = date.today()
    try:
        for source_ticker, spec in COMMODITY_SPECS.items():
            try:
                underlying = spec["upstox_underlying"]
                lot_size = spec["lot_size"]

                spot = get_underlying_spot(underlying)
                if spot is None:
                    summaries.append(f"{underlying}: skipped (no spot)")
                    continue
                expiry = _monthly_expiry(underlying, today)
                if expiry is None:
                    summaries.append(f"{underlying}: skipped (no expiry)")
                    continue
                strike = pick_atm_strike(underlying, spot)
                straddle_id = uuid4().hex

                legs_emitted = 0
                for option_type in ("CE", "PE"):
                    if _has_open_option(db, underlying, strike, expiry, option_type):
                        continue
                    snap = get_option_snapshot(underlying, strike, expiry, option_type)
                    reason = validate_option_leg(
                        snap, strike=float(strike), option_type=option_type,
                        reference_spot=spot,
                        strike_interval=strike_interval_for(underlying),
                        expiry=expiry, today=today,
                    )
                    if reason is not None:
                        logger.info(
                            "[commodity_proactive] untradeable leg %s %s %s — %s",
                            underlying, strike, option_type, reason,
                        )
                        continue
                    premium = snap.premium
                    # Allocation guard — per-leg notional = premium * lot_size * lots
                    if not can_open(db, asset_class="option",
                                    notional=premium * lot_size * OPTION_LOTS_PER_TRADE):
                        logger.info(
                            "[commodity_proactive] cap exceeded for %s leg %s; skipping",
                            underlying, option_type,
                        )
                        continue
                    if _emit_proactive_leg(
                        db, source_ticker=source_ticker, underlying=underlying,
                        strike=strike, expiry=expiry, option_type=option_type,
                        premium=premium, lot_size=lot_size, straddle_id=straddle_id,
                        snapshot=snap,
                    ):
                        legs_emitted += 1
                summaries.append(
                    f"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"
                )
            except Exception as e:
                logger.exception(f"commodity proactive for {source_ticker} failed: {e}")
                summaries.append(f"{source_ticker}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no commodities"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("commodity_proactive fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("commodity_proactive")
