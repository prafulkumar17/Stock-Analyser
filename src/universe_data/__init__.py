"""MCX commodity universe — config, lot/tick economics, macro drivers."""
import json
from functools import lru_cache
from pathlib import Path

from src.data.schemas import MCXSymbolConfig


_DATA_FILE = Path(__file__).parent / "mcx_universe.json"


@lru_cache(maxsize=1)
def load_mcx_universe() -> dict[str, MCXSymbolConfig]:
    """Load and validate the full MCX universe. Cached after first call."""
    raw = json.loads(_DATA_FILE.read_text())
    return {symbol: MCXSymbolConfig(**cfg) for symbol, cfg in raw.items()}
