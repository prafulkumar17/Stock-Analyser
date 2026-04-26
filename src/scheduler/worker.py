"""
Standalone worker entrypoint.

Usage:
    python -m src.scheduler.worker

Runs the scheduler as a foreground process. FastAPI is NOT started by this
entrypoint — use `uvicorn src.main:app` separately if you want the API too,
but pass APP_DISABLE_SCHEDULER=1 to suppress the embedded scheduler in that
case (so you don't have two schedulers fighting over the same DB).
"""
import logging
import signal
import time

from src.data.database import init_db
from src.scheduler.scheduler import start, stop


logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main():
    init_db()
    sched = start(embedded_in_api=False)
    logger.info("Scheduler started in worker mode. Jobs:")
    for j in sched.get_jobs():
        logger.info(f"  {j.id}  next_run={j.next_run_time}")
    logger.info("Press Ctrl-C to stop.")

    # Install signal handlers for graceful shutdown
    def _shutdown(signum, frame):
        logger.info("Shutdown signal received, stopping scheduler...")
        stop()
        logger.info("Stopped.")
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        _shutdown(None, None)


if __name__ == "__main__":
    main()
