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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from src.api.stock_routes import router as stock_router
from src.api.analysis_routes import router as analysis_router
from src.data.database import init_db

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


@app.on_event("startup")
def on_startup():
    """Initialize database on application startup."""
    init_db()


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
        call_ids = run_brain_for_article(art, db=db)
        return {"emitted_call_ids": call_ids, "count": len(call_ids)}
    finally:
        db.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.main:app", host="127.0.0.1", port=8000, reload=True)
