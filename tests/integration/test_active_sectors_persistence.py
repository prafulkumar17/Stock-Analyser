"""Verify active sectors survive a scheduler restart (they live in DB)."""
import pytest

from src.data.database import ActiveSector
from src.scheduler.sectors import (
    set_active_sectors, get_active_sectors,
    seed_active_sectors_if_empty,
)


@pytest.mark.integration
def test_active_sectors_persist_across_seed_calls(in_memory_db):
    """User sets ['Banking']; subsequent seed-if-empty must NOT clobber it."""
    set_active_sectors(["Banking"], in_memory_db)
    assert get_active_sectors(in_memory_db) == ["Banking"]

    # Simulate a scheduler restart calling seed_active_sectors_if_empty
    seed_active_sectors_if_empty(in_memory_db)

    # User's choice survived
    assert get_active_sectors(in_memory_db) == ["Banking"]


@pytest.mark.integration
def test_seed_only_runs_when_table_empty(in_memory_db):
    seed_active_sectors_if_empty(in_memory_db)
    seeded = sorted(get_active_sectors(in_memory_db))
    assert seeded == ["Commodities", "Energy", "IT"]

    # Run again — no change
    seed_active_sectors_if_empty(in_memory_db)
    assert sorted(get_active_sectors(in_memory_db)) == seeded
