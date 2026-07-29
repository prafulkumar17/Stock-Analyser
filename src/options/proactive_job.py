"""
option_proactive_job — first Monday of each month, 09:30 IST.

Proposes an ATM straddle (CE + PE) on NIFTY and another on BankNIFTY for the
current month's monthly expiry. Each straddle = 2 pending TradeProposals
sharing a common straddle_id; approval (src/options/approval.py) is what
actually opens a leg as a PaperTrade.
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
    get_underlying_spot, get_option_premium, get_available_expiries,
    get_option_snapshot, OptionSnapshot,
)
from src.options.strike_picker import pick_atm_strike, strike_interval_for
from src.options.ledger_helpers import OPTION_LOTS_PER_TRADE
from src.options.atr import atr_pct_for_underlying
from src.options.levels import (
    compute_option_levels, validate_option_leg,
)
from src.options.proposals import create_proposal
from src.ledger.allocation_guard import can_open
from src.notifier.trade_guard import flush_rejections


logger = logging.getLogger(__name__)


def _monthly_expiry(underlying: str, today: date) -> Optional[date]:
    """Pick the current month's monthly expiry, or next month's if <7 days away."""
    available = get_available_expiries(underlying)
    if not available:
        return None
    # Monthly expiry = last Thursday in a given month (which NSE serves).
    # We pick the one in the current calendar month with a >7 day buffer,
    # else next month's.
    cutoff = today + timedelta(days=7)
    # Find expiries in this calendar month
    this_month = [e for e in available if e.year == today.year and e.month == today.month]
    if this_month:
        latest_this_month = max(this_month)
        if latest_this_month >= cutoff:
            return latest_this_month
    # Fall through to next month's latest
    next_year = today.year + (1 if today.month == 12 else 0)
    next_month_num = 1 if today.month == 12 else today.month + 1
    next_month = [e for e in available if e.year == next_year and e.month == next_month_num]
    if next_month:
        return max(next_month)
    # Fall back to longest available
    return available[-1]


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    """True if this exact contract already has an open trade OR a pending
    proposal awaiting approval — either way a duplicate leg would be redundant.

    Proposals no longer auto-open a PaperTrade (Task C4), so the open-trade
    check alone would let the same leg get re-proposed on every re-run until
    someone approves/rejects it; the pending-proposal check restores the
    original cooldown/dedup guarantee.
    """
    if db.query(PaperTrade).filter_by(
        option_underlying=underlying, option_strike=strike,
        option_expiry=expiry, option_type=option_type,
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


def _lot_size_for(underlying: str) -> int:
    return 50 if underlying == "NIFTY" else 15


def _emit_leg(db, *, underlying, strike, expiry, option_type, premium,
              straddle_id, snapshot: OptionSnapshot = None) -> bool:
    """Create BrainCall + TradeProposal for one leg of a straddle (atomic).

    Approval (src/options/approval.py) is what actually opens the trade,
    at a fresh premium — not this job.

    Returns True if the leg was proposed, False if it was skipped because the
    snapshot couldn't support real stop/target levels.
    """
    synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                    f"{expiry.isoformat()}")
    lot_size = _lot_size_for(underlying)
    today = date.today()
    levels = compute_option_levels(
        entry=premium,
        delta=snapshot.delta if snapshot is not None else None,
        underlying_atr_pct=atr_pct_for_underlying(underlying),
        underlying_spot=snapshot.underlying_spot if snapshot is not None else None,
    )
    if levels is None:
        logger.info(
            "[option_proactive] no Greek-based levels for %s %s %s; skipping leg",
            underlying, strike, option_type,
        )
        return False
    opt_stop, opt_target = levels
    bc = BrainCall(
        call_id=uuid4().hex,
        article_id=f"option-proactive-{straddle_id}-{option_type}",
        ticker=synthetic_id,
        direction="BUY",
        entry_price=f"premium {premium:.2f}",
        entry_window="market open",
        stop_loss=opt_stop, target_price=opt_target,
        time_horizon_days=(expiry - today).days,
        reasoning=(f"Proactive monthly straddle: {underlying} {strike} "
                   f"{option_type} expiring {expiry.isoformat()}."),
        tier_depth=1, tier_conflict="Confirmed", conviction=0.6,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="open", data_freshness="fresh",
        sector=None, generated_by="option_proactive",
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
                        instrument_summary=summary, segment="NSE")
    except Exception:
        db.rollback()
        raise
    return True


def option_proactive_job():
    """Propose monthly ATM straddles on NIFTY and BankNIFTY."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="option_proactive")
    db.add(run); db.commit()
    summaries: list[str] = []
    today = date.today()
    try:
        for underlying in ("NIFTY", "BANKNIFTY"):
            try:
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
                            "[option_proactive] untradeable leg %s %s %s — %s",
                            underlying, strike, option_type, reason,
                        )
                        continue
                    premium = snap.premium
                    # Allocation guard — per-leg notional = premium * lot_size * lots
                    lot_size = _lot_size_for(underlying)
                    if not can_open(db, asset_class="option",
                                    notional=premium * lot_size * OPTION_LOTS_PER_TRADE):
                        logger.info(
                            "[option_proactive] cap exceeded for %s leg %s; skipping",
                            underlying, option_type,
                        )
                        continue
                    if _emit_leg(db, underlying=underlying, strike=strike,
                                 expiry=expiry, option_type=option_type,
                                 premium=premium, straddle_id=straddle_id,
                                 snapshot=snap):
                        legs_emitted += 1
                summaries.append(
                    f"{underlying}: {legs_emitted} legs at {strike} ({expiry.isoformat()})"
                )
            except Exception as e:
                logger.exception(f"proactive scan for {underlying} failed: {e}")
                summaries.append(f"{underlying}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no underlyings"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("option_proactive fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("option_proactive")
