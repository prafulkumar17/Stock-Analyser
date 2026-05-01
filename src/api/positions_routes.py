"""FastAPI router for /positions/* endpoints."""
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi import APIRouter, HTTPException

from src.agents.orchestrator import run_analysis
from src.brain.per_asset_validator import raw_to_snapshot
from src.brain.position_analyser import compare_thesis
from src.data.database import (
    BrainCall,
    PaperTrade,
    PositionAnalysisResult,
    PositionAnalysisRun,
    SessionLocal,
)

router = APIRouter(prefix="/positions", tags=["Positions"])

_MAX_WORKERS = 3


@router.post("/analyse")
def trigger_analysis():
    """
    Snapshot all open PaperTrades and start a background analysis job.

    For each equity/option position: runs a fresh run_analysis() pipeline
    then calls Gemini to compare the original BrainCall thesis against
    current conditions, returning HOLD/EXIT/REVERSE + updated conviction.

    MF positions receive the original reasoning only (re-analysis not
    supported for mutual fund scheme codes).

    Returns immediately with a job_id; poll GET /positions/analyse/{job_id}.
    """
    db = SessionLocal()
    try:
        trades = db.query(PaperTrade).filter_by(status="open").all()
        if not trades:
            return {"detail": "no open positions"}

        call_ids = [t.call_id for t in trades]
        brain_calls = {
            bc.call_id: bc
            for bc in db.query(BrainCall).filter(BrainCall.call_id.in_(call_ids)).all()
        }

        # Snapshot to plain dicts before closing the session — avoids
        # detached-instance errors when the background thread accesses them.
        positions = [_trade_to_dict(t) for t in trades]
        bc_data_map = {cid: _bc_to_dict(bc) for cid, bc in brain_calls.items()}

        run_id = uuid.uuid4().hex
        triggered_at = datetime.utcnow()
        run = PositionAnalysisRun(
            run_id=run_id,
            total_positions=len(positions),
            status="pending",
            triggered_at=triggered_at,
        )
        db.add(run)
        db.commit()
    finally:
        db.close()

    thread = threading.Thread(
        target=_run_analysis_job,
        args=(run_id, positions, bc_data_map),
        daemon=False,
    )
    thread.start()

    return {
        "job_id": run_id,
        "status": "pending",
        "total_positions": len(positions),
        "triggered_at": triggered_at.isoformat(),
    }


@router.get("/analyse/{job_id}")
def get_analysis(job_id: str):
    """
    Poll a running position analysis job.

    Returns the run status plus all results written so far.
    Safe to call mid-run — partial results are returned as they complete.
    Results are ordered by insertion (completion) order.
    """
    db = SessionLocal()
    try:
        run = db.query(PositionAnalysisRun).filter_by(run_id=job_id).first()
        if not run:
            raise HTTPException(status_code=404, detail=f"job_id '{job_id}' not found")

        results = (
            db.query(PositionAnalysisResult)
            .filter_by(run_id=job_id)
            .order_by(PositionAnalysisResult.id)
            .all()
        )

        return {
            "job_id": run.run_id,
            "status": run.status,
            "total_positions": run.total_positions,
            "completed_positions": run.completed_positions,
            "triggered_at": run.triggered_at.isoformat() if run.triggered_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "error": run.error,
            "results": [_format_result(r) for r in results],
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Background job
# ---------------------------------------------------------------------------

def _run_analysis_job(
    run_id: str,
    positions: list[dict],
    bc_data_map: dict[str, dict],
) -> None:
    """
    Background job: mark running → analyse all positions → mark completed.

    MF positions are written immediately (no LLM). Equity/option positions
    run in a ThreadPoolExecutor (pure I/O + LLM, no DB writes in workers).
    DB writes are serialized in this thread after the executor finishes.
    """
    db = SessionLocal()
    try:
        run = db.query(PositionAnalysisRun).filter_by(run_id=run_id).first()
        run.status = "running"
        db.commit()

        mf_positions = [p for p in positions if p["asset_class"] == "mf"]
        analysable = [p for p in positions if p["asset_class"] in ("equity", "option")]

        for p in mf_positions:
            bc = bc_data_map.get(p["call_id"], {})
            _write_result(db, run, p, bc, {
                "action": None,
                "updated_conviction": None,
                "reasoning": bc.get("reasoning"),
                "changes": None,
                "note": "Re-analysis not supported for MF positions",
                "error": None,
            })

        error_positions = [p for p in analysable if not bc_data_map.get(p["call_id"])]
        analysable_with_bc = [(p, bc_data_map[p["call_id"]]) for p in analysable if bc_data_map.get(p["call_id"])]

        for p in error_positions:
            _write_result(db, run, p, {}, {
                "action": None, "updated_conviction": None,
                "reasoning": None, "changes": None,
                "note": None, "error": "BrainCall not found for this trade",
            })

        # Submit all, let the executor wait for completion, then write results
        # sequentially. All futures are done by the time the `with` exits.
        future_to_pos: dict = {}
        with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
            for p, bc in analysable_with_bc:
                future_to_pos[pool.submit(_analyse_one, p, bc)] = (p, bc)

        for future, (p, bc) in future_to_pos.items():
            try:
                verdict = future.result()
            except Exception as exc:
                verdict = {
                    "action": None, "updated_conviction": None,
                    "reasoning": None, "changes": None,
                    "note": None, "error": str(exc),
                }
            _write_result(db, run, p, bc, verdict)

        run.status = "completed"
        run.finished_at = datetime.utcnow()
        db.commit()

    except Exception as exc:
        try:
            _set_run_error(db, run_id, str(exc))
        except Exception:
            pass
    finally:
        db.close()


def _analyse_one(position: dict, bc_data: dict) -> dict:
    """
    Fetch fresh analysis + run Gemini comparison for one equity/option position.

    Called from a thread-pool worker. Does NO database writes — run_analysis()
    is used directly (bypassing the cache layer) to avoid concurrent SQLite
    write contention from multiple workers hitting per_asset_snapshots.
    """
    ticker = (
        position["option_underlying"]
        if position["asset_class"] == "option"
        else position["ticker"]
    )
    raw = run_analysis(ticker)
    snapshot = raw_to_snapshot(raw)
    return compare_thesis(bc_data, position, snapshot)


# ---------------------------------------------------------------------------
# DB helpers — all called from the single job thread (serialised writes)
# ---------------------------------------------------------------------------

def _write_result(db, run: PositionAnalysisRun, position: dict, bc_data: dict, verdict: dict) -> None:
    now = datetime.utcnow()
    opened_at = position.get("opened_at")
    days_open = (now - opened_at).days if opened_at else None

    row = PositionAnalysisResult(
        run_id=run.run_id,
        trade_id=position["trade_id"],
        ticker=position["ticker"],
        direction=position["direction"],
        asset_class=position["asset_class"],
        entry_price=position.get("entry_price"),
        current_price=position.get("current_price"),
        unrealized_pnl_inr=position.get("unrealized_pnl_inr"),
        days_open=days_open,
        original_conviction=bc_data.get("conviction") if bc_data else None,
        updated_conviction=verdict.get("updated_conviction"),
        action=verdict.get("action"),
        reasoning=verdict.get("reasoning"),
        changes_json=json.dumps(verdict["changes"]) if verdict.get("changes") else None,
        note=verdict.get("note"),
        analysed_at=now,
        error=verdict.get("error"),
    )
    db.add(row)
    run.completed_positions = (run.completed_positions or 0) + 1
    db.commit()


def _set_run_error(db, run_id: str, error: str) -> None:
    run = db.query(PositionAnalysisRun).filter_by(run_id=run_id).first()
    if run:
        run.status = "error"
        run.error = error
        run.finished_at = datetime.utcnow()
        db.commit()


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _trade_to_dict(t: PaperTrade) -> dict:
    return {
        "trade_id": t.trade_id,
        "call_id": t.call_id,
        "ticker": t.ticker,
        "direction": t.direction,
        "asset_class": t.asset_class,
        "entry_price": t.entry_price,
        "current_price": t.current_price,
        "unrealized_pnl_inr": t.unrealized_pnl_inr,
        "notional_inr": t.notional_inr,
        "time_horizon_days": t.time_horizon_days,
        "tier": t.tier,
        "conflict_bucket": t.conflict_bucket,
        "stop_loss": t.stop_loss,
        "target_price": t.target_price,
        "opened_at": t.opened_at,
        "option_underlying": t.option_underlying,
    }


def _bc_to_dict(bc: BrainCall) -> dict:
    return {
        "call_id": bc.call_id,
        "conviction": bc.conviction,
        "reasoning": bc.reasoning,
        "ripple_chain_json": bc.ripple_chain_json,
    }


def _format_result(r: PositionAnalysisResult) -> dict:
    return {
        "trade_id": r.trade_id,
        "ticker": r.ticker,
        "direction": r.direction,
        "asset_class": r.asset_class,
        "entry_price": r.entry_price,
        "current_price": r.current_price,
        "unrealized_pnl_inr": r.unrealized_pnl_inr,
        "days_open": r.days_open,
        "original_conviction": r.original_conviction,
        "updated_conviction": r.updated_conviction,
        "action": r.action,
        "reasoning": r.reasoning,
        "changes": json.loads(r.changes_json) if r.changes_json else None,
        "note": r.note,
        "analysed_at": r.analysed_at.isoformat() if r.analysed_at else None,
        "error": r.error,
    }
