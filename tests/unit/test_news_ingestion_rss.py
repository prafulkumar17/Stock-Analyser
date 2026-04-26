"""Tests for the RSS bundle path of news_ingestion."""
from pathlib import Path
import respx
import httpx

from src.brain.news_ingestion import fetch_rss_bundle, RSS_FEEDS


def test_fetch_rss_returns_normalized_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_rss.xml").read_text()
    with respx.mock(base_url="https://example.com") as mock:
        mock.get("/feed.xml").mock(return_value=httpx.Response(200, text=fixture))
        articles = fetch_rss_bundle(feeds=[("sample", "https://example.com/feed.xml")])

    assert len(articles) == 2
    titles = [a.title for a in articles]
    assert "Iran strikes oil tankers in Strait of Hormuz" in titles
    assert all(a.source == "rss-sample" for a in articles)
    assert all(a.article_id for a in articles)
    assert all(a.url for a in articles)


def test_default_feeds_list_includes_indian_sources():
    """Sanity check: the default RSS bundle covers ET, Mint, Business Standard, Moneycontrol."""
    names = {name for name, _ in RSS_FEEDS}
    assert "economictimes" in names
    assert "mint" in names
    assert "business-standard" in names
    assert "moneycontrol" in names
