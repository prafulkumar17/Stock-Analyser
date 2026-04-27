"""
MF universe loader.

Loads the static `mf_universe.json` once at module import and exposes
helpers for filtering by sector. The universe is curated; each entry has:
  - scheme_code (AMFI ID)
  - scheme_name
  - amc (fund house)
  - category (large_cap / mid_cap / small_cap / flexi_cap / index /
              hybrid_aggressive / sector_*)
  - sector (one of the canonical Phase 2 sectors, or 'Other' for
            broad-market funds)
"""
import json
from pathlib import Path


_DATA_FILE = Path(__file__).parent / "universe_data" / "mf_universe.json"
_DATA = json.loads(_DATA_FILE.read_text())
_SCHEMES: list[dict] = _DATA["schemes"]


def load_universe() -> list[dict]:
    """Return the full list of MF universe entries."""
    return list(_SCHEMES)


def all_schemes() -> list[dict]:
    """Alias for load_universe()."""
    return load_universe()


def schemes_for_sector(sector: str) -> list[dict]:
    """Return schemes tagged with the given sector. Empty list if no match."""
    return [s for s in _SCHEMES if s.get("sector") == sector]
