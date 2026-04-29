"""Tests for the GDELT 2.0 ingestion path."""
import json
from pathlib import Path

import respx
import httpx

from src.brain.news_ingestion import fetch_gdelt


def test_fetch_gdelt_returns_normalized_articles():
    fixture = (Path(__file__).parent / "fixtures" / "sample_gdelt.json").read_text()
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(200, text=fixture)
        )
        articles = fetch_gdelt(query="india OR indian", max_records=10)

    assert len(articles) == 2
    assert any("Iran strikes" in a.title for a in articles)
    assert all(a.source == "gdelt" for a in articles)


def test_fetch_gdelt_handles_empty_response():
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(200, text='{"articles": []}')
        )
        articles = fetch_gdelt(query="x")
    assert articles == []


def test_fetch_gdelt_returns_empty_on_429_rate_limit():
    """GDELT throttles with a plain-text 429, not JSON. Don't crash."""
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(
                429,
                text="Please limit requests to one every 5 seconds...",
            )
        )
        articles = fetch_gdelt(query="x")
    assert articles == []


def test_fetch_gdelt_returns_empty_on_other_non_200():
    with respx.mock(base_url="https://api.gdeltproject.org") as mock:
        mock.get("/api/v2/doc/doc").mock(
            return_value=httpx.Response(502, text="Bad Gateway")
        )
        articles = fetch_gdelt(query="x")
    assert articles == []
