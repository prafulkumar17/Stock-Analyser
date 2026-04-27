"""Tests for MF universe loader + sector filter."""
from src.mf.universe import (
    load_universe, schemes_for_sector, all_schemes,
)


def test_load_universe_returns_schemes_list():
    schemes = load_universe()
    assert isinstance(schemes, list)
    assert len(schemes) > 10  # we ship at least a starter list
    sample = schemes[0]
    assert "scheme_code" in sample
    assert "scheme_name" in sample
    assert "amc" in sample
    assert "category" in sample
    assert "sector" in sample


def test_schemes_for_sector_filters_correctly():
    it_schemes = schemes_for_sector("IT")
    # All returned schemes should have sector=IT
    for s in it_schemes:
        assert s["sector"] == "IT"
    # Should include at least the well-known IT funds
    names = [s["scheme_name"] for s in it_schemes]
    assert any("Tata Digital India" in n for n in names)


def test_schemes_for_sector_other():
    """The 'Other' sector covers broad-market funds (large/mid/small/flexi/index)."""
    other_schemes = schemes_for_sector("Other")
    categories = {s["category"] for s in other_schemes}
    assert "large_cap" in categories
    assert "flexi_cap" in categories
    assert "index" in categories


def test_schemes_for_sector_empty_for_unknown():
    """Sectors with no MFs (e.g., Aviation) should return empty list, not raise."""
    aviation = schemes_for_sector("Aviation")
    assert aviation == []


def test_all_schemes_returns_full_list():
    everything = all_schemes()
    assert len(everything) == len(load_universe())
