"""Tests for the dedup orchestrator (the public ingest_all() entrypoint)."""
from datetime import datetime
from src.brain.news_ingestion import ingest_all
from src.brain.schemas import Article
from src.data.database import ProcessedArticle


def test_ingest_all_skips_already_processed(in_memory_db, monkeypatch):
    # Pre-mark one article as processed
    existing_id = "already-processed-123"
    in_memory_db.add(ProcessedArticle(
        article_id=existing_id, source="rss-test", fetched_at=datetime.utcnow(),
    ))
    in_memory_db.commit()

    fake_articles = [
        Article(article_id=existing_id, source="rss-test", title="old",
                url="u1", published_at="t1"),
        Article(article_id="new-456", source="rss-test", title="new",
                url="u2", published_at="t2"),
    ]
    monkeypatch.setattr("src.brain.news_ingestion.fetch_rss_bundle", lambda: fake_articles)
    monkeypatch.setattr("src.brain.news_ingestion.fetch_gdelt", lambda **k: [])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_nse_filings", lambda: [])

    result = ingest_all(db=in_memory_db)
    ids = [a.article_id for a in result]
    assert "new-456" in ids
    assert existing_id not in ids


def test_ingest_all_dedupes_within_batch(in_memory_db, monkeypatch):
    """If two sources return the same article_id, only one comes through."""
    a1 = Article(article_id="dup", source="rss-a", title="x", url="u", published_at="t")
    a2 = Article(article_id="dup", source="gdelt", title="x", url="u", published_at="t")
    monkeypatch.setattr("src.brain.news_ingestion.fetch_rss_bundle", lambda: [a1])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_gdelt", lambda **k: [a2])
    monkeypatch.setattr("src.brain.news_ingestion.fetch_nse_filings", lambda: [])

    result = ingest_all(db=in_memory_db)
    assert len(result) == 1
