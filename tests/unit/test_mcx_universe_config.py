"""Tests for MCX universe config loading and schema validation."""
import json
from pathlib import Path

import pytest


REQUIRED_SYMBOLS = {
    "GOLD", "SILVER", "CRUDEOIL", "NATURALGAS", "COPPER",
    "ZINC", "ALUMINIUM", "NICKEL", "LEAD", "COTTON",
}


def test_mcx_universe_json_file_exists():
    p = Path("src/universe_data/mcx_universe.json")
    assert p.exists()


def test_mcx_universe_has_all_ten_symbols():
    p = Path("src/universe_data/mcx_universe.json")
    raw = json.loads(p.read_text())
    assert set(raw.keys()) == REQUIRED_SYMBOLS


def test_mcx_universe_each_symbol_validates_against_pydantic_model():
    from src.data.schemas import MCXSymbolConfig
    raw = json.loads(Path("src/universe_data/mcx_universe.json").read_text())
    for symbol, cfg in raw.items():
        MCXSymbolConfig(**cfg)


def test_mcx_universe_each_symbol_has_min_3_macro_drivers_and_5_keywords():
    raw = json.loads(Path("src/universe_data/mcx_universe.json").read_text())
    for symbol, cfg in raw.items():
        assert len(cfg["primary_macro_drivers"]) >= 3, (
            f"{symbol} has fewer than 3 macro drivers")
        assert len(cfg["news_keywords"]) >= 5, (
            f"{symbol} has fewer than 5 news keywords")


def test_load_mcx_universe_returns_dict_of_pydantic_models():
    from src.universe_data import load_mcx_universe
    from src.data.schemas import MCXSymbolConfig
    cfg = load_mcx_universe()
    assert isinstance(cfg, dict)
    assert set(cfg.keys()) == REQUIRED_SYMBOLS
    for v in cfg.values():
        assert isinstance(v, MCXSymbolConfig)


def test_mcx_universe_lot_sizes_match_known_contracts():
    raw = json.loads(Path("src/universe_data/mcx_universe.json").read_text())
    assert raw["GOLD"]["lot_size"] == 100
    assert raw["SILVER"]["lot_size"] == 30
    assert raw["CRUDEOIL"]["lot_size"] == 100
    assert raw["NATURALGAS"]["lot_size"] == 1250
    assert raw["NATURALGAS"]["tick_size"] == 0.10
