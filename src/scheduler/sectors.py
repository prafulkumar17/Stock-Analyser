"""
Sector taxonomy and active-sector management.

`sector_for_ticker(ticker)` is a pure lookup against the static JSON map
plus rules for MCX symbols and off-list tickers.

The active-sector list lives in the `active_sectors` table, queried/edited
via the public functions here.
"""
import json
import re
from pathlib import Path

from sqlalchemy.orm import Session

from src.data.database import ActiveSector


_DATA_FILE = Path(__file__).parent.parent / "brain" / "universe_data" / "sectors.json"
_DATA = json.loads(_DATA_FILE.read_text())

CANONICAL_SECTORS: list[str] = _DATA["sectors"]
TICKER_TO_SECTOR: dict[str, str] = _DATA["ticker_to_sector"]

DEFAULT_SEED_ACTIVE: list[str] = ["IT", "Energy", "Commodities"]

_MCX_PATTERN = re.compile(r"^MCX_[A-Z_]+$")


def sector_for_ticker(ticker: str) -> str:
    """Return canonical sector for a ticker. 'Other' for unknowns."""
    if ticker in TICKER_TO_SECTOR:
        return TICKER_TO_SECTOR[ticker]
    if _MCX_PATTERN.match(ticker):
        return "Commodities"
    return "Other"


def available_sectors() -> list[str]:
    """Return the canonical list of sector names."""
    return list(CANONICAL_SECTORS)


def get_active_sectors(db: Session) -> list[str]:
    """Return list of sector names currently enabled."""
    rows = (db.query(ActiveSector)
              .filter(ActiveSector.enabled == True)  # noqa: E712
              .all())
    return [r.sector for r in rows]


def set_active_sectors(sectors: list[str], db: Session) -> None:
    """Replace the active-sector list. Raises ValueError on unknown sector."""
    for s in sectors:
        if s not in CANONICAL_SECTORS:
            raise ValueError(f"unknown sector: {s}")

    # Replace: clear all, add the new ones.
    db.query(ActiveSector).delete()
    for s in sectors:
        db.add(ActiveSector(sector=s, enabled=True))
    db.commit()


def seed_active_sectors_if_empty(db: Session) -> None:
    """If active_sectors table is empty, seed with DEFAULT_SEED_ACTIVE."""
    if db.query(ActiveSector).count() == 0:
        set_active_sectors(DEFAULT_SEED_ACTIVE, db)
