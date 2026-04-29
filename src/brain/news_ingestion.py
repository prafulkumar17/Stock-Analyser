"""
News ingestion for the brain.

Sources (Phase 1):
- RSS bundle: Economic Times, Mint, Business Standard, Moneycontrol
- GDELT 2.0 (added in Task 8)
- NSE/BSE corporate filings (added in Task 9)

All sources free, no API keys required. Output: list[Article] deduped against
the processed_articles table.
"""
import hashlib
import json
from typing import Iterable

import feedparser
import httpx
from sqlalchemy.orm import Session

from src.brain.schemas import Article
from src.data.database import ProcessedArticle


RSS_FEEDS: list[tuple[str, str]] = [
    ("economictimes", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("mint", "https://www.livemint.com/rss/markets"),
    ("business-standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("moneycontrol", "https://www.moneycontrol.com/rss/business.xml"),
]


def _article_id(url: str, title: str) -> str:
    return hashlib.sha256(f"{url}||{title}".encode("utf-8")).hexdigest()[:32]


def fetch_rss_bundle(feeds: Iterable[tuple[str, str]] | None = None) -> list[Article]:
    """
    Fetch and normalize entries from an RSS feed bundle.

    Args:
        feeds: iterable of (source_name, url) tuples. Defaults to RSS_FEEDS.

    Returns:
        List of Article. Errors per-feed are swallowed (logged) so a single
        bad feed does not poison the whole batch.
    """
    feeds = list(feeds or RSS_FEEDS)
    out: list[Article] = []
    for name, url in feeds:
        try:
            resp = httpx.get(url, timeout=10.0, follow_redirects=True,
                             headers={"User-Agent": "Mozilla/5.0 (StockBrain/1.0)"})
            parsed = feedparser.parse(resp.text)
        except Exception as e:
            print(f"[news_ingestion] RSS fetch failed for {name}: {e}")
            continue

        for entry in parsed.entries:
            title = entry.get("title", "").strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue
            published = entry.get("published") or entry.get("updated") or ""
            summary = entry.get("summary", "").strip()
            out.append(Article(
                article_id=_article_id(link, title),
                source=f"rss-{name}",
                title=title,
                url=link,
                published_at=published,
                summary=summary,
            ))
    return out


GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"


def fetch_gdelt(
    query: str = "india OR indian OR mumbai OR rupee OR sensex OR nifty",
    max_records: int = 50,
    timespan: str = "1h",
) -> list[Article]:
    """
    Fetch articles from GDELT 2.0 Doc API.

    Args:
        query: GDELT query string. Defaults to India-focused finance/macro.
        max_records: cap on results.
        timespan: lookback window (e.g. "1h", "24h").

    Returns:
        List of Article. Empty on any error.
    """
    params = {
        "query": query,
        "mode": "ArtList",
        "format": "JSON",
        "timespan": timespan,
        "maxrecords": str(max_records),
    }
    try:
        resp = httpx.get(GDELT_URL, params=params, timeout=15.0)
        if resp.status_code == 429:
            # GDELT throttles with a plain-text 429 body, not JSON. Don't crash —
            # the next news_poll will retry naturally.
            print(f"[news_ingestion] GDELT rate-limited (429): {resp.text[:120]}")
            return []
        if resp.status_code != 200:
            print(f"[news_ingestion] GDELT non-200 ({resp.status_code}): "
                  f"{resp.text[:120]}")
            return []
        data = json.loads(resp.text)
    except Exception as e:
        print(f"[news_ingestion] GDELT fetch failed: {e}")
        return []

    out: list[Article] = []
    for item in data.get("articles", []):
        title = item.get("title", "").strip()
        url = item.get("url", "").strip()
        if not title or not url:
            continue
        # GDELT uses YYYYMMDDTHHMMSSZ format
        pub = item.get("seendate", "")
        out.append(Article(
            article_id=_article_id(url, title),
            source="gdelt",
            title=title,
            url=url,
            published_at=pub,
            summary="",  # GDELT doesn't provide summary in ArtList mode
        ))
    return out


NSE_FILINGS_URL = "https://www.nseindia.com/api/corporate-announcements"

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (StockBrain/1.0)",
    "Accept": "application/json",
    "Accept-Language": "en-US,en;q=0.9",
}


def fetch_nse_filings() -> list[Article]:
    """
    Fetch recent corporate announcements from NSE.

    NSE requires browser-like headers; without them the API returns 401.
    """
    try:
        # NSE requires `index=equities` — without it the endpoint returns
        # text/html "Missing index" instead of JSON.
        resp = httpx.get(NSE_FILINGS_URL,
                         params={"index": "equities"},
                         headers=NSE_HEADERS, timeout=15.0)
        if resp.status_code != 200:
            print(f"[news_ingestion] NSE filings non-200 ({resp.status_code}): "
                  f"{resp.text[:120]}")
            return []
        data = json.loads(resp.text)
    except Exception as e:
        print(f"[news_ingestion] NSE filings fetch failed: {e}")
        return []

    if not isinstance(data, list):
        return []

    out: list[Article] = []
    for item in data:
        symbol = item.get("symbol", "")
        # NSE field shape (verified live 2026-04-29):
        #   desc          → short subject ("Copy of Newspaper Publication")
        #   attchmntText  → longer body ("Vardhman Special Steels Limited has informed...")
        # The previous mapping looked for a non-existent "subject" field and dropped
        # every row silently.
        subject = item.get("desc", "")
        body = item.get("attchmntText", "")
        url = item.get("attchmntFile", "")
        if not symbol or not subject:
            continue
        title = f"{symbol}: {subject}"
        out.append(Article(
            article_id=_article_id(url or title, title),
            source="nse-filing",
            title=title,
            url=url,
            published_at=item.get("an_dt", ""),
            summary=body,
        ))
    return out


def ingest_all(db: Session) -> list[Article]:
    """
    Pull from all sources, dedupe within batch and against processed_articles.

    Returns only previously-unseen articles. Does NOT mark them processed —
    that's the brain orchestrator's responsibility (transactional with emit).
    """
    raw = fetch_rss_bundle() + fetch_gdelt() + fetch_nse_filings()

    # In-batch dedup
    seen_ids: set[str] = set()
    in_batch: list[Article] = []
    for a in raw:
        if a.article_id in seen_ids:
            continue
        seen_ids.add(a.article_id)
        in_batch.append(a)

    # DB-level dedup (against processed_articles)
    if not in_batch:
        return []
    existing = {
        row[0]
        for row in db.query(ProcessedArticle.article_id)
                     .filter(ProcessedArticle.article_id.in_(seen_ids))
                     .all()
    }
    return [a for a in in_batch if a.article_id not in existing]
