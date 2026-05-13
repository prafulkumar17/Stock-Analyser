"""Tests for the universe validator."""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from src.brain.schemas import RippleNode
from src.brain.universe import (
    NIFTY_TICKERS, is_in_core_universe, normalize_mcx, validate_assets,
    _yfinance_volume_check,
)
from src.data.database import UniverseNomination


def test_is_in_core_universe_recognises_nifty_and_mcx():
    assert is_in_core_universe("RELIANCE.NS")
    assert is_in_core_universe("MCX_CRUDEOIL")
    assert not is_in_core_universe("RANDOM.NS")
    # MCX_CRUDE is the LLM's non-canonical shorthand — must NOT be in the
    # core universe (Upstox has no such asset_symbol). normalize_mcx() is
    # the only thing that should turn it into MCX_CRUDEOIL.
    assert not is_in_core_universe("MCX_CRUDE")


def test_hpcl_shorthand_not_in_nifty_universe():
    """Regression: 'HPCL.NS' is not an NSE-listed ticker; HINDPETRO.NS is."""
    assert "HINDPETRO.NS" in NIFTY_TICKERS
    assert "HPCL.NS" not in NIFTY_TICKERS


def test_normalize_mcx_maps_aliases_to_canonical():
    assert normalize_mcx("MCX_CRUDE") == "MCX_CRUDEOIL"        # alias 'crude'
    assert normalize_mcx("MCX_WTI") == "MCX_CRUDEOIL"          # alias 'WTI'
    assert normalize_mcx("MCX_BRENT") == "MCX_CRUDEOIL"        # alias 'Brent'
    assert normalize_mcx("MCX_NG") == "MCX_NATURALGAS"         # alias 'NG'
    # Canonical names pass through.
    assert normalize_mcx("MCX_GOLD") == "MCX_GOLD"
    assert normalize_mcx("MCX_CRUDEOIL") == "MCX_CRUDEOIL"
    # Non-MCX hints pass through.
    assert normalize_mcx("RELIANCE.NS") == "RELIANCE.NS"
    # Unknown MCX token passes through (will be dropped by validate_assets).
    assert normalize_mcx("MCX_NONSENSE") == "MCX_NONSENSE"


def test_validate_assets_filters_to_universe(in_memory_db):
    nodes = [
        RippleNode(asset_hint="RELIANCE.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
        # LLM emits non-canonical 'MCX_CRUDE'; validator must normalize it.
        RippleNode(asset_hint="MCX_CRUDE", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
        RippleNode(asset_hint="FAKE.NS", direction="BUY",
                   conviction=0.7, reasoning="x", tier=1),
    ]
    # Patch nominate path to reject FAKE.NS
    with patch("src.brain.universe._yfinance_volume_check", return_value=(False, 0.0)):
        out = validate_assets(nodes, db=in_memory_db)
    tickers = [n.asset_hint for n in out]
    assert "RELIANCE.NS" in tickers
    assert "MCX_CRUDEOIL" in tickers   # normalized from MCX_CRUDE
    assert "MCX_CRUDE" not in tickers
    assert "FAKE.NS" not in tickers


def test_validate_assets_uses_nomination_cache(in_memory_db):
    """If a ticker has a fresh cache row, no yfinance call should happen."""
    in_memory_db.add(UniverseNomination(
        ticker="MIDCAP.NS", valid=True, avg_volume_inr=2_00_00_000,  # 2 Cr
        validated_at=datetime.utcnow() - timedelta(days=5),
    ))
    in_memory_db.commit()

    nodes = [RippleNode(asset_hint="MIDCAP.NS", direction="BUY",
                        conviction=0.7, reasoning="x", tier=1)]
    # If yfinance is called we'd raise — assert it's not by patching with side_effect
    with patch("src.brain.universe._yfinance_volume_check",
               side_effect=AssertionError("should be cached")):
        out = validate_assets(nodes, db=in_memory_db)
    assert len(out) == 1
    assert out[0].asset_hint == "MIDCAP.NS"


def test_validate_assets_logs_validation_failures(in_memory_db):
    from src.data.database import ValidationFailure

    nodes = [RippleNode(asset_hint="HALLUCINATED.NS", direction="BUY",
                        conviction=0.7, reasoning="x", tier=1)]
    with patch("src.brain.universe._yfinance_volume_check", return_value=(False, 0.0)):
        validate_assets(nodes, db=in_memory_db)

    failures = in_memory_db.query(ValidationFailure).all()
    assert len(failures) == 1
    assert failures[0].asset_hint == "HALLUCINATED.NS"
