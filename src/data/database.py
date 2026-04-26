"""
Database — SQLAlchemy models and session management.
Supports SQLite (default) and PostgreSQL (via DATABASE_URL env var).
"""
import os
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker
from dotenv import load_dotenv

load_dotenv()

# Database configuration: use DATABASE_URL if set, otherwise default to SQLite
DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    DB_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "test.db"
    )
    DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class ScanResult(Base):
    """Stores market scanner results."""
    __tablename__ = "scan_results"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    scan_date = Column(DateTime, default=datetime.utcnow)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_sentiment_score = Column(Float)
    final_opportunity_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)


class StockAnalysis(Base):
    """Stores individual stock analysis results."""
    __tablename__ = "stock_analyses"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True, nullable=False)
    analysis_date = Column(DateTime, default=datetime.utcnow)
    company_name = Column(String)
    industry = Column(String)
    sector = Column(String)
    technical_score = Column(Float)
    fundamental_score = Column(Float)
    news_score = Column(Float)
    final_score = Column(Float)
    trend = Column(String)
    recommendation = Column(String)
    confidence = Column(Float)
    reasoning = Column(Text)
    entry_price = Column(String)
    stop_loss = Column(Float)
    target_price = Column(Float)
    report_json = Column(Text)  # Full report as JSON
    research_json = Column(Text)  # Post-decision research as JSON


class NewsArticle(Base):
    """Stores fetched news articles for reference / vector search."""
    __tablename__ = "news_articles"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, index=True)
    title = Column(String)
    summary = Column(Text)
    source = Column(String)
    url = Column(String)
    publication_date = Column(String)
    fetched_at = Column(DateTime, default=datetime.utcnow)
    sentiment = Column(String)


def init_db():
    """Initialize the database schema."""
    Base.metadata.create_all(bind=engine)
    print(f"Database initialized: {DATABASE_URL}")


def get_db():
    """Dependency for FastAPI — yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
