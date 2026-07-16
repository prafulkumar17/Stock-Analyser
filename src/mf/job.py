"""
mf_scan_job — Friday 16:00 IST proactive MF scanner.

For each active sector:
  1. Pick top-1 scheme by Sharpe ratio (skipping schemes with open positions)
  2. Emit a BrainCall with asset_class='mf'
  3. Open a PaperTrade via the existing PaperTradeLedger (works as-is because
     stop/target are Optional, falling through to time-based exit at 90 days)
"""
import logging
import time
from datetime import datetime
from uuid import uuid4

from src.data.database import (
    BrainCall, PaperTrade, SessionLocal, SchedulerJobRun,
)
from src.mf.scanner import pick_top_for_sector
from src.ledger.allocation_guard import can_open
from src.notifier.ledger import PaperTradeLedger, TRADE_SIZE_INR
from src.notifier.trade_guard import flush_rejections
from src.scheduler.sectors import get_active_sectors


logger = logging.getLogger(__name__)


# MF exit policy: 8% downside stop, 30% upside target on NAV at pick time.
# Matches the 90-day MF horizon and the trade_guard requirement that every
# trade have explicit stop+target.
MF_STOP_RATIO = 0.92
MF_TARGET_RATIO = 1.30


def _emit_call(db, sector: str, pick: dict) -> BrainCall:
    """Create the BrainCall row for an MF pick."""
    article_id = f"mfscan-{sector}-{int(time.time() * 1000)}-{uuid4().hex[:6]}"
    call_id = uuid4().hex
    nav = pick["latest_nav"]
    call = BrainCall(
        call_id=call_id,
        article_id=article_id,
        ticker=pick["scheme_code"],          # reuse ticker column for scheme code
        direction="BUY",
        entry_price=f"NAV {nav:.2f}",
        entry_window="next 1 day",
        stop_loss=nav * MF_STOP_RATIO,
        target_price=nav * MF_TARGET_RATIO,
        time_horizon_days=90,
        reasoning=(f"Top-Sharpe pick for sector {sector} (Sharpe {pick['sharpe']:.2f}). "
                   f"{pick['scheme_name']}."),
        tier_depth=1,
        tier_conflict="Confirmed",
        conviction=0.7,
        ripple_chain_json="[]",
        source_news_json="[]",
        per_asset_snapshot_json="{}",
        thesis_id=uuid4().hex,
        emit_market_state="closed",
        data_freshness="fresh",
        sector=sector,
        generated_by="mf_scan",
        hour_bucket=int(time.time() // 3600),
        # Phase 4a fields
        asset_class="mf",
        mf_scheme_code=pick["scheme_code"],
        mf_scheme_name=pick["scheme_name"],
        mf_category=pick.get("category"),
        sharpe_at_pick=pick["sharpe"],
        nav_history_window_days=365,
    )
    db.add(call)
    db.commit()
    return call


def mf_scan_job():
    """For each active sector, pick top-1 MF by Sharpe and open a 90-day pseudo-trade."""
    db = SessionLocal()
    run = SchedulerJobRun(job_name="mf_scan")
    db.add(run); db.commit()
    summaries: list[str] = []
    try:
        active = get_active_sectors(db)
        ledger = PaperTradeLedger(db)
        for sector in active:
            try:
                pick = pick_top_for_sector(sector, db)
                if pick is None:
                    summaries.append(f"{sector}: skipped (no eligible funds)")
                    continue
                # Allocation guard — MF sized at TRADE_SIZE_INR fixed
                if not can_open(db, asset_class="mf", notional=TRADE_SIZE_INR):
                    summaries.append(f"{sector}: skipped (cap_exceeded)")
                    continue
                call = _emit_call(db, sector, pick)
                if ledger.open_trade(call, current_price=pick["latest_nav"]) is None:
                    summaries.append(f"{sector}: skipped (no stop/target)")
                    continue
                # The trade was opened as equity-default; we need to set MF metadata
                trade = db.query(PaperTrade).filter_by(call_id=call.call_id).one()
                trade.asset_class = "mf"
                trade.mf_scheme_code = pick["scheme_code"]
                trade.mf_scheme_name = pick["scheme_name"]
                trade.mf_category = pick.get("category")
                trade.sharpe_at_pick = pick["sharpe"]
                trade.nav_history_window_days = 365
                db.commit()
                summaries.append(
                    f"{sector}: {pick['scheme_name']} (Sharpe {pick['sharpe']:.2f})")
            except Exception as e:
                logger.exception(f"mf_scan per-sector failure for {sector}: {e}")
                summaries.append(f"{sector}: failed ({e})")

        run.status = "success"
        run.summary = "; ".join(summaries) if summaries else "no active sectors"
    except Exception as e:
        run.status = "error"
        run.error = str(e)
        logger.exception("mf_scan fatal error")
    finally:
        run.finished_at = datetime.utcnow()
        db.commit()
        db.close()
        flush_rejections("mf_scan")
