"""FastAPI router for /scheduler/* endpoints."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc

from src.data.database import (
    ActiveSector, SchedulerJobRun, SessionLocal,
)
from src.scheduler.scheduler import get_scheduler, is_embedded_in_api
from src.scheduler.sectors import (
    available_sectors, get_active_sectors, set_active_sectors,
)


router = APIRouter(prefix="/scheduler", tags=["Scheduler"])


class ActiveSectorsRequest(BaseModel):
    active: list[str]


@router.get("/status")
def get_status():
    """Snapshot of scheduler state, jobs, and active sectors."""
    sched = get_scheduler()
    db = SessionLocal()
    try:
        active = get_active_sectors(db)
        # Pull last_run/last_status from the most recent SchedulerJobRun per job
        last_run_by_job: dict[str, SchedulerJobRun] = {}
        runs = (db.query(SchedulerJobRun)
                  .order_by(desc(SchedulerJobRun.started_at))
                  .limit(50).all())
        for r in runs:
            if r.job_name not in last_run_by_job:
                last_run_by_job[r.job_name] = r

        jobs_out = []
        if sched is not None:
            for j in sched.get_jobs():
                last = last_run_by_job.get(j.id)
                jobs_out.append({
                    "id": j.id,
                    "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
                    "last_run": last.started_at.isoformat() if last else None,
                    "last_status": last.status if last else None,
                })
        return {
            "scheduler_running": sched is not None,
            "embedded_in_api": is_embedded_in_api(),
            "jobs": jobs_out,
            "active_sectors": active,
        }
    finally:
        db.close()


@router.get("/runs")
def get_runs(
    since: Optional[str] = Query(None, description="ISO-8601 timestamp"),
    job: Optional[str] = Query(None),
    limit: int = Query(50, le=500),
):
    """Paginated job-run history."""
    db = SessionLocal()
    try:
        q = db.query(SchedulerJobRun)
        if since:
            try:
                cutoff = datetime.fromisoformat(since)
                q = q.filter(SchedulerJobRun.started_at >= cutoff)
            except ValueError:
                raise HTTPException(400, f"invalid 'since' timestamp: {since}")
        if job:
            q = q.filter(SchedulerJobRun.job_name == job)
        rows = q.order_by(desc(SchedulerJobRun.started_at)).limit(limit).all()
        return {
            "runs": [{
                "id": r.id, "job_name": r.job_name,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "status": r.status, "summary": r.summary, "error": r.error,
            } for r in rows],
            "count": len(rows),
        }
    finally:
        db.close()


@router.get("/active-sectors")
def get_active_sectors_endpoint():
    """Current active sector list + the canonical available list."""
    db = SessionLocal()
    try:
        return {
            "active": get_active_sectors(db),
            "available": available_sectors(),
        }
    finally:
        db.close()


@router.put("/active-sectors")
def put_active_sectors(req: ActiveSectorsRequest):
    """Replace active sector list. Validates against canonical list."""
    db = SessionLocal()
    try:
        try:
            set_active_sectors(req.active, db)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {
            "active": get_active_sectors(db),
            "updated_at": datetime.utcnow().isoformat(),
        }
    finally:
        db.close()
