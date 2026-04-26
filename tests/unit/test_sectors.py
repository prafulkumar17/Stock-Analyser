"""Tests for sector_for_ticker and active-sector queries."""
import pytest

from src.scheduler.sectors import (
    sector_for_ticker, available_sectors,
    get_active_sectors, set_active_sectors, seed_active_sectors_if_empty,
)
from src.data.database import ActiveSector


@pytest.mark.parametrize("ticker, expected", [
    ("TCS.NS", "IT"),
    ("INFY.NS", "IT"),
    ("HDFCBANK.NS", "Banking"),
    ("RELIANCE.NS", "Energy"),
    ("IGL.NS", "Energy"),
    ("INDIGO.NS", "Aviation"),
    ("MCX_GOLD", "Commodities"),
    ("MCX_CRUDE", "Commodities"),
    ("MCX_NATURAL_GAS", "Commodities"),
    ("UNKNOWN.NS", "Other"),
    ("FAKE.BO", "Other"),
])
def test_sector_for_ticker(ticker, expected):
    assert sector_for_ticker(ticker) == expected


def test_available_sectors_contains_canonical_list():
    sectors = available_sectors()
    assert "IT" in sectors
    assert "Commodities" in sectors
    assert "Other" in sectors
    assert len(sectors) == 17


def test_get_active_sectors_empty(in_memory_db):
    assert get_active_sectors(in_memory_db) == []


def test_set_active_sectors_replaces(in_memory_db):
    set_active_sectors(["IT", "Energy"], in_memory_db)
    assert sorted(get_active_sectors(in_memory_db)) == ["Energy", "IT"]

    # Replace, not append
    set_active_sectors(["Banking"], in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]


def test_set_active_sectors_rejects_unknown(in_memory_db):
    with pytest.raises(ValueError, match="unknown sector"):
        set_active_sectors(["NotASector"], in_memory_db)


def test_seed_active_sectors_only_when_empty(in_memory_db):
    # Empty -> seeds defaults
    seed_active_sectors_if_empty(in_memory_db)
    seeded = sorted(get_active_sectors(in_memory_db))
    assert seeded == ["Commodities", "Energy", "IT"]

    # Non-empty -> no-op
    set_active_sectors(["Banking"], in_memory_db)
    seed_active_sectors_if_empty(in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]
