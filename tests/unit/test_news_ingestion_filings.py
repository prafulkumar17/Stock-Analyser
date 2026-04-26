"""Tests for NSE/BSE corporate filings ingestion."""
from pathlib import Path
import respx
import httpx

from src.brain.news_ingestion import fetch_nse_filings


def test_fetch_nse_filings_returns_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_nse_filings.json").read_text()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/corporate-announcements").mock(
            return_value=httpx.Response(200, text=fixture)
        )
        articles = fetch_nse_filings()

    assert len(articles) == 1
    assert "TCS" in articles[0].title
    assert articles[0].source == "nse-filing"
