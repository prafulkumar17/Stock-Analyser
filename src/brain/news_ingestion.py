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
from typing import Iterable

import feedparser
import httpx

from src.brain.schemas import Article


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
