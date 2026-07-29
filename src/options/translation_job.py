"""
option_translation_job — every 5 min.

For new BrainCalls in (last_run, now] with asset_class='equity', high-conviction
(tier=1, Confirmed, conv≥0.75): translate to a NIFTY/BankNIFTY index option
PROPOSAL per the rules in spec. Approval (src/options/approval.py) is what
actually opens the trade, at a fresh premium. Cooldown prevents duplicate
(underlying, strike, expiry, CE/PE) proposals/trades.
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
)
from src.options.strike_picker import (
    pick_atm_strike, underlying_for_sector, pick_expiry, strike_interval_for,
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

INSTANT_CONVICTION_THRESHOLD = 0.75


def _is_high_conviction_equity(call: BrainCall) -> bool:
    return ((call.asset_class or "equity") == "equity"
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= INSTANT_CONVICTION_THRESHOLD)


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


def _already_translated(db, source_call_id: str) -> bool:
    """True if we've already emitted an option for this source equity call."""
    return db.query(BrainCall).filter_by(
        article_id=f"option-translate-{source_call_id}",
        asset_class="option",
    ).first() is not None


def _lot_size_for(underlying: str) -> int:
    return 50 if underlying == "NIFTY" else 15


def _last_success_timestamp(db) -> Optional[datetime]:
    """When did this job last finish successfully? None if never."""
    last = (db.query(SchedulerJobRun)
              .filter_by(job_name="option_translation", status="success")
              .order_by(SchedulerJobRun.finished_at.desc())
              .first())
    return last.finished_at if last and last.finished_at else None


def option_translation_job():
    """Translate high-conviction equity BrainCalls into index option positions."""
    db = SessionLocal()
    # Get the last-success timestamp BEFORE creating this run's record
    since = _last_success_timestamp(db) or (datetime.utcnow() - timedelta(hours=1))
    run = SchedulerJobRun(job_name="option_translation")
    db.add(run); db.commit()

    emitted = 0
    skipped_low_conv = 0
    skipped_cooldown = 0
    skipped_no_quote = 0
    skipped_already_translated = 0
    skipped_unsupported_sector = 0
    skipped_cap = 0
    try:
        # Only consider equity calls that arrived since our last successful run.
        # First-run fallback: 1 hour of history.
        candidates = (db.query(BrainCall)
                        .filter(BrainCall.asset_class == "equity",
                                BrainCall.timestamp >= since)
                        .all())
        today = date.today()

        for call in candidates:
            try:
                if not _is_high_conviction_equity(call):
                    skipped_low_conv += 1
                    continue
                if _already_translated(db, call.call_id):
                    skipped_already_translated += 1
                    continue

                underlying = underlying_for_sector(call.sector or "")
                if underlying is None:
                    skipped_unsupported_sector += 1
                    continue

                spot = get_underlying_spot(underlying)
                if spot is None:
                    logger.warning(f"no spot for {underlying}; skipping {call.call_id}")
                    continue
                expiry = pick_expiry(underlying, call.time_horizon_days or 5, today)
                if expiry is None:
                    logger.warning(f"no expiry for {underlying}; skipping {call.call_id}")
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
                        "[option_translation] untradeable leg %s %s %s — %s",
                        underlying, strike, option_type, reason,
                    )
                    continue
                premium = snapshot.premium

                lot_size = _lot_size_for(underlying)
                # Allocation guard — option notional = premium * lot_size * lots
                notional = premium * lot_size * OPTION_LOTS_PER_TRADE
                if not can_open(db, asset_class="option", notional=notional):
                    skipped_cap += 1
                    logger.info(
                        "[option_translation] option cap exceeded; skipping %s",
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
                    article_id=f"option-translate-{call.call_id}",
                    ticker=synthetic_id,
                    direction="BUY",  # always BUY in v1
                    entry_price=f"premium {premium:.2f}",
                    entry_window="now",
                    stop_loss=opt_stop,
                    target_price=opt_target,
                    time_horizon_days=(expiry - today).days,
                    reasoning=(f"Option translation of {call.ticker} {call.direction} "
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
                    generated_by="option_translation",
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
                        instrument_summary=summary, segment="NSE",
                    )
                    if proposal is None:
                        continue
                    emitted += 1
                except Exception:
                    db.rollback()
                    raise   # re-raised; outer per-call try/except logs and continues
            except Exception as e:
                logger.exception(f"translation failed for {call.call_id}: {e}")

        run.status = "success"
        run.summary = (
            f"{emitted} emitted; "
            f"skipped: {skipped_low_conv} low_conv, "
            f"{skipped_already_translated} already, "
            f"{skipped_unsupported_sector} sector, "
            f"{skipped_cooldown} cooldown, "
            f"{skipped_no_quote} no_quote, "
            f"{skipped_cap} cap_exceeded"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("option_translation fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("option_translation")
