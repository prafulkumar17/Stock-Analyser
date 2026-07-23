"""Fundamentals service is yfinance-only after FMP removal."""
import src.services.fundamentals_service as fs


def test_get_company_fundamentals_is_yfinance_only(monkeypatch):
    monkeypatch.setattr(fs, "get_fundamentals_yfinance", lambda t: {"pe_ratio": 12.3})
    data = fs.get_company_fundamentals("DEVYANI.NS")
    assert data == {"pe_ratio": 12.3}


def test_fmp_fully_removed():
    # No FMP function, key, or base URL should remain — no wasted 403 calls.
    assert not hasattr(fs, "get_fundamentals_fmp")
    assert not hasattr(fs, "FMP_API_KEY")
    assert not hasattr(fs, "FMP_BASE")
