"""News service is Finnhub-primary (live) after NewsAPI removal."""
import src.services.news_service as ns


def test_newsapi_fully_removed():
    # No NewsAPI function or key should remain — no stale/rate-limited source.
    assert not hasattr(ns, "get_news_newsapi")
    assert not hasattr(ns, "NEWS_API_KEY")


def test_get_company_news_prefers_finnhub_live(monkeypatch):
    monkeypatch.setattr(ns, "get_news_finnhub", lambda t, d=30: [{"title": "live"}])

    def _no_fallback(*a, **k):
        raise AssertionError("must not fall back when Finnhub returns data")

    monkeypatch.setattr(ns, "get_mc_news_for_ticker", _no_fallback)
    monkeypatch.setattr(ns, "get_news_yfinance", _no_fallback)

    assert ns.get_company_news("RELIANCE.NS") == [{"title": "live"}]
