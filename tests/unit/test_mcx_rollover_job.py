"""Tests for the MCX universe monthly-rollover job."""
import gzip
import io
import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import respx


def _instruments_payload():
    rows = [
        {"instrument_key": "MCX_FO|GOLD20260605", "name": "GOLD", "asset_symbol": "GOLD",
         "segment": "MCX_FO", "instrument_type": "FUT", "expiry": "2026-06-05"},
        {"instrument_key": "MCX_FO|GOLD20260805", "name": "GOLD", "asset_symbol": "GOLD",
         "segment": "MCX_FO", "instrument_type": "FUT", "expiry": "2026-08-05"},
        {"instrument_key": "MCX_FO|SILVER20260630", "name": "SILVER", "asset_symbol": "SILVER",
         "segment": "MCX_FO", "instrument_type": "FUT", "expiry": "2026-06-30"},
    ]
    raw = json.dumps(rows).encode("utf-8")
    return gzip.compress(raw)


def test_rollover_picks_next_expiry_per_symbol(tmp_path, monkeypatch):
    from src.services import mcx_rollover_job

    cfg_path = tmp_path / "mcx_universe.json"
    cfg_path.write_text(json.dumps({
        "GOLD": {
            "name": "Gold",
            "instrument_key_active": "MCX_FO|GOLD20260505",
            "instrument_key_previous": None,
            "lot_size": 100, "lot_unit": "grams",
            "tick_size": 1.0, "tick_value_inr": 100,
            "expiry_cycle": "monthly",
            "trading_hours_ist": ["09:00", "23:30"],
            "primary_macro_drivers": ["A", "B", "C"],
            "news_keywords": ["a", "b", "c", "d", "e"],
            "correlated_assets": [],
        },
        "SILVER": {
            "name": "Silver",
            "instrument_key_active": "MCX_FO|SILVER20260530",
            "instrument_key_previous": None,
            "lot_size": 30, "lot_unit": "kg",
            "tick_size": 1.0, "tick_value_inr": 30,
            "expiry_cycle": "monthly",
            "trading_hours_ist": ["09:00", "23:30"],
            "primary_macro_drivers": ["A", "B", "C"],
            "news_keywords": ["a", "b", "c", "d", "e"],
            "correlated_assets": [],
        },
    }))

    monkeypatch.setattr(mcx_rollover_job, "UNIVERSE_FILE", cfg_path)

    with respx.mock(base_url="https://assets.upstox.com") as mock:
        mock.get("/market-quote/instruments/exchange/MCX.json.gz").mock(
            return_value=httpx.Response(
                200, content=_instruments_payload(),
                headers={"content-type": "application/gzip"},
            )
        )
        diff = mcx_rollover_job.run_rollover(today=date(2026, 6, 1), dry_run=False)

    raw = json.loads(cfg_path.read_text())
    assert raw["GOLD"]["instrument_key_active"] == "MCX_FO|GOLD20260605"
    assert raw["GOLD"]["instrument_key_previous"] == "MCX_FO|GOLD20260505"
    assert raw["SILVER"]["instrument_key_active"] == "MCX_FO|SILVER20260630"
    assert "GOLD" in diff
    assert diff["GOLD"]["new_active"] == "MCX_FO|GOLD20260605"


def test_rollover_dry_run_does_not_write(tmp_path, monkeypatch):
    from src.services import mcx_rollover_job

    cfg_path = tmp_path / "mcx_universe.json"
    initial = {
        "GOLD": {
            "name": "Gold",
            "instrument_key_active": "MCX_FO|GOLD20260505",
            "instrument_key_previous": None,
            "lot_size": 100, "lot_unit": "grams",
            "tick_size": 1.0, "tick_value_inr": 100,
            "expiry_cycle": "monthly",
            "trading_hours_ist": ["09:00", "23:30"],
            "primary_macro_drivers": ["A", "B", "C"],
            "news_keywords": ["a", "b", "c", "d", "e"],
            "correlated_assets": [],
        }
    }
    cfg_path.write_text(json.dumps(initial))
    monkeypatch.setattr(mcx_rollover_job, "UNIVERSE_FILE", cfg_path)

    with respx.mock(base_url="https://assets.upstox.com") as mock:
        mock.get("/market-quote/instruments/exchange/MCX.json.gz").mock(
            return_value=httpx.Response(200, content=_instruments_payload()),
        )
        diff = mcx_rollover_job.run_rollover(today=date(2026, 6, 1), dry_run=True)

    assert json.loads(cfg_path.read_text()) == initial
    assert "GOLD" in diff


def test_rollover_keeps_lkg_on_fetch_failure(tmp_path, monkeypatch, caplog):
    from src.services import mcx_rollover_job

    cfg_path = tmp_path / "mcx_universe.json"
    initial = {
        "GOLD": {
            "name": "Gold",
            "instrument_key_active": "MCX_FO|GOLD-OLD",
            "instrument_key_previous": None,
            "lot_size": 100, "lot_unit": "grams",
            "tick_size": 1.0, "tick_value_inr": 100,
            "expiry_cycle": "monthly",
            "trading_hours_ist": ["09:00", "23:30"],
            "primary_macro_drivers": ["A", "B", "C"],
            "news_keywords": ["a", "b", "c", "d", "e"],
            "correlated_assets": [],
        }
    }
    cfg_path.write_text(json.dumps(initial))
    monkeypatch.setattr(mcx_rollover_job, "UNIVERSE_FILE", cfg_path)

    with respx.mock(base_url="https://assets.upstox.com") as mock:
        mock.get("/market-quote/instruments/exchange/MCX.json.gz").mock(
            return_value=httpx.Response(503),
        )
        with caplog.at_level("WARNING"):
            diff = mcx_rollover_job.run_rollover(today=date(2026, 6, 1), dry_run=False)

    assert diff == {}
    assert json.loads(cfg_path.read_text()) == initial
    assert any("instruments fetch failed" in r.message.lower() or
               "503" in r.message for r in caplog.records)


def test_rollover_atomic_write_uses_temp_then_rename(tmp_path, monkeypatch):
    from src.services import mcx_rollover_job

    cfg_path = tmp_path / "mcx_universe.json"
    cfg_path.write_text(json.dumps({
        "GOLD": {
            "name": "Gold",
            "instrument_key_active": "MCX_FO|GOLD20260505",
            "instrument_key_previous": None,
            "lot_size": 100, "lot_unit": "grams",
            "tick_size": 1.0, "tick_value_inr": 100,
            "expiry_cycle": "monthly",
            "trading_hours_ist": ["09:00", "23:30"],
            "primary_macro_drivers": ["A", "B", "C"],
            "news_keywords": ["a", "b", "c", "d", "e"],
            "correlated_assets": [],
        }
    }))
    monkeypatch.setattr(mcx_rollover_job, "UNIVERSE_FILE", cfg_path)

    with respx.mock(base_url="https://assets.upstox.com") as mock:
        mock.get("/market-quote/instruments/exchange/MCX.json.gz").mock(
            return_value=httpx.Response(200, content=_instruments_payload()),
        )
        mcx_rollover_job.run_rollover(today=date(2026, 6, 1), dry_run=False)

    assert not (cfg_path.parent / (cfg_path.name + ".tmp")).exists()
