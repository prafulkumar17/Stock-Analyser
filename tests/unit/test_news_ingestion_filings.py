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
    assert "Q4 Results" in articles[0].title  # subject from `desc` field
    assert "12% revenue growth" in articles[0].summary  # body from `attchmntText`
    assert articles[0].source == "nse-filing"


def test_fetch_nse_filings_sends_index_equities_param():
    """Without index=equities NSE returns text/html "Missing index" not JSON."""
    fixture = (Path(__file__).parent / "fixtures" / "sample_nse_filings.json").read_text()
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        route = mock.get("/api/corporate-announcements").mock(
            return_value=httpx.Response(200, text=fixture)
        )
        fetch_nse_filings()
    # respx exposes the captured request on the route
    assert route.called
    captured = route.calls.last.request
    assert "index=equities" in str(captured.url)


def test_fetch_nse_filings_returns_empty_on_non_200():
    """200 with 'Missing index' body shouldn't crash; non-200 also shouldn't."""
    with respx.mock(base_url="https://www.nseindia.com") as mock:
        mock.get("/api/corporate-announcements").mock(
            return_value=httpx.Response(503, text="Service Unavailable")
        )
        articles = fetch_nse_filings()
    assert articles == []
