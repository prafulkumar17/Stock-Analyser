"""Tests for MCX dispatch in the per-asset validator."""
from unittest.mock import patch
import json

import pytest


def test_mcx_symbol_calls_commodity_orchestrator(patched_llm, in_memory_db):
    from src.brain import per_asset_validator

    called = {"equity": 0, "commodity": 0}

    def _fake_commodity(symbol):
        called["commodity"] += 1
        return {
            "company": {"ticker": symbol},
            "technical": {"score": 7.0, "trend": "Bullish",
                          "current_price": 71800, "rsi": 65},
            "fundamental": {"score": 7.0, "summary": "macro bullish"},
            "recommendation": {
                "decision": "BUY", "final_score": 7.5,
                "entry_price": "71800", "stop_loss": 71500,
                "target_price": 72500, "confidence": 75,
                "reasoning": "OPEC cut",
            },
            "commodity_metadata": {"lot_size": 100, "lot_unit": "barrels",
                                   "macro_score": 7.5},
        }

    def _fake_equity(ticker):
        called["equity"] += 1
        return {}

    with patch.object(per_asset_validator, "run_analysis", _fake_equity), \
         patch.object(per_asset_validator, "run_commodity_analysis", _fake_commodity):
        snap = per_asset_validator.get_snapshot("MCX_CRUDEOIL", in_memory_db)

    assert called["commodity"] == 1
    assert called["equity"] == 0
    assert snap.decision == "BUY"
    assert snap.final_score == 7.5


def test_mcx_cache_key_distinct_from_equity(patched_llm, in_memory_db):
    from src.brain import per_asset_validator

    def _fake_commodity(symbol):
        return {
            "company": {"ticker": symbol},
            "technical": {"score": 7.0, "trend": "Bullish", "current_price": 71800},
            "fundamental": {"score": 7.0, "summary": ""},
            "recommendation": {"decision": "BUY", "final_score": 7.5,
                               "entry_price": "71800", "confidence": 75,
                               "reasoning": ""},
            "commodity_metadata": {"lot_size": 100, "lot_unit": "grams"},
        }

    with patch.object(per_asset_validator, "run_analysis",
                      lambda *_: {"recommendation": {"decision": "HOLD"}}), \
         patch.object(per_asset_validator, "run_commodity_analysis", _fake_commodity):
        snap_mcx = per_asset_validator.get_snapshot("MCX_GOLD", in_memory_db)

    assert snap_mcx.decision == "BUY"

    from src.data.database import PerAssetSnapshotCache
    rows = in_memory_db.query(PerAssetSnapshotCache).all()
    assert len(rows) == 1
    assert rows[0].ticker.startswith("MCX_") or rows[0].ticker == "MCX_GOLD"


def test_per_asset_snapshot_includes_commodity_metadata(patched_llm, in_memory_db):
    from src.brain import per_asset_validator
    from src.data.database import PerAssetSnapshotCache

    def _fake(symbol):
        return {
            "company": {"ticker": symbol},
            "technical": {"score": 7.0, "trend": "Bullish", "current_price": 71800},
            "fundamental": {"score": 7.0, "summary": ""},
            "recommendation": {"decision": "BUY", "final_score": 7.5,
                               "entry_price": "71800", "confidence": 75,
                               "reasoning": ""},
            "commodity_metadata": {"lot_size": 100, "lot_unit": "grams",
                                   "macro_score": 7.5},
        }

    with patch.object(per_asset_validator, "run_commodity_analysis", _fake):
        per_asset_validator.get_snapshot("MCX_GOLD", in_memory_db)

    row = in_memory_db.query(PerAssetSnapshotCache).first()
    raw = json.loads(row.snapshot_json)
    assert raw["commodity_metadata"]["lot_size"] == 100
