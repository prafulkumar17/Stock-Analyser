"""
Stock Research AI — FastAPI Application Entry Point
Serves the stock analysis API on Uvicorn.
"""
import sys
import codecs

# Fix for Windows 'charmap' encoding errors during logging/printing special chars
if sys.stdout and hasattr(sys.stdout, 'encoding') and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'xmlcharrefreplace')
    sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'xmlcharrefreplace')

from src.logging_config import configure_logging
configure_logging()

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from src.api.analysis_routes import router as analysis_router
from src.api.portfolio_data_routes import router as portfolio_data_router
from src.api.portfolio_route import router as portfolio_router
from src.api.positions_routes import router as positions_router
from src.api.proposals_routes import router as proposals_router
from src.api.stock_routes import router as stock_router
from src.data.database import init_db
from src.scheduler.routes import router as scheduler_router

app = FastAPI(
    title="Stock Research AI",
    description=(
        "AI-powered stock research system that analyzes stocks using "
        "fundamentals, technical indicators, trend analysis, and news sentiment. "
        "Provides BUY/HOLD/SELL recommendations with detailed reasoning."
    ),
    version="1.0.0",
)

# CORS middleware for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(stock_router)
app.include_router(analysis_router)
app.include_router(scheduler_router)
app.include_router(positions_router)
app.include_router(portfolio_router)
app.include_router(portfolio_data_router)
app.include_router(proposals_router)


@app.on_event("startup")
def on_startup():
    """Initialize database and start the brain scheduler."""
    import os
    init_db()
    if os.getenv("APP_DISABLE_SCHEDULER") == "1":
        return
    from src.scheduler.scheduler import start as start_scheduler
    start_scheduler(embedded_in_api=True)


@app.on_event("shutdown")
def on_shutdown():
    """Cleanly shut down the scheduler."""
    from src.scheduler.scheduler import stop as stop_scheduler
    stop_scheduler()


@app.get("/")
async def root():
    return {
        "message": "Stock Research AI API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "full_analysis": "POST /stock/analyze/{ticker}",
            "market_scan": "POST /stock/scan",
            "stock_research": "POST /stock/research/{ticker}",
            "commodity_research": "POST /stock/research/commodity/{commodity}",
            "technical": "GET /analysis/technical/{ticker}",
            "fundamental": "GET /analysis/fundamental/{ticker}",
            "trend": "GET /analysis/trend/{ticker}",
            "news": "GET /analysis/news/{ticker}",
            "moneycontrol_news": "GET /analysis/moneycontrol/{query}",
            "scheduler_status": "GET /scheduler/status",
            "scheduler_runs": "GET /scheduler/runs",
            "active_sectors": "GET/PUT /scheduler/active-sectors",
        },
    }


@app.get("/health")
async def health_check():
    return {"status": "ok"}


@app.post("/brain/run-article")
async def brain_run_article(article: dict):
    """
    Debug endpoint: run the brain for a single article.
    Body: {"article": {"article_id": "...", "source": "...", "title": "...", ...}}
    """
    from src.brain.orchestrator import run_brain_for_article
    from src.brain.schemas import Article
    from src.data.database import SessionLocal

    art = Article(**article["article"])
    db = SessionLocal()
    try:
        call_ids = await run_in_threadpool(run_brain_for_article, art, db=db)
        return {"emitted_call_ids": call_ids, "count": len(call_ids)}
    finally:
        db.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.main:app", host="127.0.0.1", port=8000, reload=True)
