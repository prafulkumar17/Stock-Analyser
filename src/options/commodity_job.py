"""
commodity_option_emit_job — every 5 min.
commodity_proactive_job — first Monday of each month at 09:30 IST.

Translates high-conviction MCX_GOLD / MCX_CRUDE BrainCalls into commodity
option positions (Goldm / Crudeoilm minis), and opens monthly straddles on
each commodity on the first Monday of the month.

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
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.options.chain_fetcher import (
    get_underlying_spot, get_option_premium,
)
from src.options.strike_picker import pick_atm_strike, pick_expiry
from src.options.ledger_helpers import open_option_trade


logger = logging.getLogger(__name__)


CONVICTION_THRESHOLD = 0.75


COMMODITY_SPECS: dict[str, dict] = {
    "MCX_GOLD":  {"upstox_underlying": "MCX_GOLDM",     "lot_size": 100, "strike_interval": 100},
    "MCX_CRUDE": {"upstox_underlying": "MCX_CRUDEOILM", "lot_size": 10,  "strike_interval": 10},
}


def _is_high_conviction_commodity(call: BrainCall) -> bool:
    return (call.ticker in COMMODITY_SPECS
            and call.tier_depth == 1
            and call.tier_conflict == "Confirmed"
            and (call.conviction or 0.0) >= CONVICTION_THRESHOLD)


def _has_open_option(db, underlying, strike, expiry, option_type) -> bool:
    return db.query(PaperTrade).filter_by(
        option_underlying=underlying,
        option_strike=strike,
        option_expiry=expiry,
        option_type=option_type,
        status="open",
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

                premium = get_option_premium(underlying, strike, expiry, option_type)
                if premium is None or premium <= 0:
                    skipped_no_quote += 1
                    continue

                synthetic_id = (f"{underlying}-{int(strike)}-{option_type}-"
                                f"{expiry.isoformat()}")
                option_call = BrainCall(
                    call_id=uuid4().hex,
                    article_id=f"option-commodity-{call.call_id}",
                    ticker=synthetic_id,
                    direction="BUY",
                    entry_price=f"premium {premium:.2f}",
                    entry_window="now",
                    stop_loss=None,
                    target_price=None,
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
                    option_lots=1,
                    straddle_id=None,
                )
                db.add(option_call)
                try:
                    open_option_trade(
                        db, option_call,
                        premium=premium, lot_size=lot_size, lots=1, straddle_id=None,
                    )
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
            f"{skipped_no_quote} no_quote"
        )
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("commodity_emit fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
