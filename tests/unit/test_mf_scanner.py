"""Tests for Sharpe computation + scheme picking."""
from unittest.mock import patch
import math

import pytest

from src.mf.scanner import (
    sharpe_ratio, pick_top_for_sector,
    RISK_FREE_RATE, MIN_HISTORY_DAYS,
)


def test_sharpe_ratio_positive_for_growing_fund():
    """A fund with steady positive returns should have positive Sharpe."""
    # Simulate 1% daily growth (highly unrealistic but pure positive trend)
    navs = [100.0 * (1.001 ** i) for i in range(365)]
    s = sharpe_ratio(navs)
    assert s > 0


def test_sharpe_ratio_negative_for_declining_fund():
    """A fund losing value should have negative Sharpe."""
    navs = [100.0 * (0.999 ** i) for i in range(365)]
    s = sharpe_ratio(navs)
    assert s < 0


def test_sharpe_ratio_returns_zero_for_zero_volatility():
    """Constant-NAV (zero volatility) should not divide by zero."""
    navs = [100.0] * 365
    s = sharpe_ratio(navs)
    assert s == 0.0  # by convention; volatility is 0, so undefined → 0


def test_sharpe_ratio_returns_nan_marker_for_short_history():
    """Insufficient history (< MIN_HISTORY_DAYS) returns float('-inf') sentinel."""
    navs = [100.0] * 30  # too few
    s = sharpe_ratio(navs)
    assert s == float("-inf")


def test_pick_top_for_sector_picks_highest_sharpe(in_memory_db, monkeypatch):
    """For a sector with multiple funds, pick the one with highest Sharpe."""
    # Schemes for sector IT
    schemes = [
        {"scheme_code": "AAA", "scheme_name": "Fund A", "amc": "X",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "BBB", "scheme_name": "Fund B", "amc": "Y",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "CCC", "scheme_name": "Fund C", "amc": "Z",
         "category": "sector_it", "sector": "IT"},
    ]
    # Fund B grows fastest → should win
    histories = {
        "AAA": [100.0 * (1.0001 ** i) for i in range(365)],
        "BBB": [100.0 * (1.0010 ** i) for i in range(365)],
        "CCC": [100.0 * (0.9999 ** i) for i in range(365)],
    }
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector",
                        lambda sec: schemes if sec == "IT" else [])
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: histories.get(code, []))
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: False)

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick is not None
    assert pick["scheme_code"] == "BBB"
    assert pick["sharpe"] > 0


def test_pick_top_for_sector_skips_already_open(in_memory_db, monkeypatch):
    """If the top fund already has an open position, pick the next best."""
    schemes = [
        {"scheme_code": "AAA", "scheme_name": "Fund A", "amc": "X",
         "category": "sector_it", "sector": "IT"},
        {"scheme_code": "BBB", "scheme_name": "Fund B", "amc": "Y",
         "category": "sector_it", "sector": "IT"},
    ]
    histories = {
        "AAA": [100.0 * (1.0010 ** i) for i in range(365)],  # higher Sharpe
        "BBB": [100.0 * (1.0005 ** i) for i in range(365)],
    }
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector",
                        lambda sec: schemes)
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: histories.get(code, []))
    # AAA already has open position → should be skipped
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: code == "AAA")

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick["scheme_code"] == "BBB"


def test_pick_top_for_sector_returns_none_when_no_funds(in_memory_db, monkeypatch):
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector", lambda sec: [])
    pick = pick_top_for_sector("Aviation", db=in_memory_db)
    assert pick is None


def test_pick_top_for_sector_skips_funds_with_short_history(in_memory_db, monkeypatch):
    """Funds with < 365 days history → not eligible."""
    schemes = [
        {"scheme_code": "NEW", "scheme_name": "New Fund", "amc": "X",
         "category": "sector_it", "sector": "IT"},
    ]
    monkeypatch.setattr("src.mf.scanner.schemes_for_sector", lambda sec: schemes)
    monkeypatch.setattr("src.mf.scanner.get_nav_history",
                        lambda code, days=365: [100.0] * 30)  # only 30 days
    monkeypatch.setattr("src.mf.scanner._has_open_position",
                        lambda code, db: False)

    pick = pick_top_for_sector("IT", db=in_memory_db)
    assert pick is None
