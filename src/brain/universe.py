"""
Universe validator — filters ripple node asset hints to a callable universe.

Strategy:
  1. Direct match against NIFTY 500 + MCX list (loaded from JSON files).
  2. For off-list tickers, check 30-day cache (UniverseNomination table).
  3. If cache miss, run yfinance volume gate; cache result.
  4. Hallucinated tickers get logged to ValidationFailure and dropped.

Natural-language hints (e.g., "PNG distributors") are NOT resolved here —
that's handled by an optional LLM resolution call elsewhere. For Phase 1 v1
we treat any non-ticker hint as invalid (logged) and rely on the LLM to
emit ticker-shaped hints.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from src.brain.schemas import RippleNode
from src.data.database import UniverseNomination, ValidationFailure


_DATA_DIR = Path(__file__).parent / "universe_data"
NIFTY_TICKERS: set[str] = set(json.loads((_DATA_DIR / "nifty500.json").read_text())["tickers"])
_MCX_DATA = json.loads((_DATA_DIR / "mcx_commodities.json").read_text())["commodities"]
MCX_SYMBOLS: set[str] = {c["symbol"] for c in _MCX_DATA}


def _build_mcx_alias_map() -> dict[str, str]:
    """
    Map MCX-tail tokens (uppercase, no spaces) to canonical MCX_* symbols.
    The brain's LLM frequently emits non-canonical shorthand like 'MCX_CRUDE'
    or 'MCX_WTI'; we accept any token equal to (a) the canonical tail or
    (b) any alias listed in mcx_commodities.json.
    """
    out: dict[str, str] = {}
    for c in _MCX_DATA:
        canonical = c["symbol"]              # e.g. "MCX_CRUDEOIL"
        out[canonical[4:]] = canonical       # canonical tail self-map: "CRUDEOIL" -> "MCX_CRUDEOIL"
        for alias in c.get("aliases", []):
            tok = alias.upper().replace(" ", "")
            # Strip "MCX" prefix in aliases like "MCX gold" so we map by bare commodity.
            if tok.startswith("MCX"):
                tok = tok[3:]
            if tok:
                out[tok] = canonical
    return out


_MCX_ALIAS_MAP: dict[str, str] = _build_mcx_alias_map()

NOMINATION_TTL_DAYS = 30
MIN_VOLUME_INR = 1_00_00_000  # ₹1 Cr average daily turnover

TICKER_PATTERN = re.compile(r"^[A-Z][A-Z0-9&\-\.]{0,15}\.(NS|BO)$")
MCX_PATTERN = re.compile(r"^MCX_[A-Z_]+$")


def is_in_core_universe(asset_hint: str) -> bool:
    return asset_hint in NIFTY_TICKERS or asset_hint in MCX_SYMBOLS


def normalize_mcx(asset_hint: str) -> str:
    """
    Resolve an MCX-shaped asset hint to its canonical symbol via the alias map.
    Non-MCX hints and unknown MCX tokens pass through unchanged.
    """
    if not asset_hint.startswith("MCX_"):
        return asset_hint
    tail = asset_hint[4:].upper().replace(" ", "")
    return _MCX_ALIAS_MAP.get(tail, asset_hint)


def _looks_like_ticker(asset_hint: str) -> bool:
    return bool(TICKER_PATTERN.match(asset_hint) or MCX_PATTERN.match(asset_hint))


def _yfinance_volume_check(ticker: str) -> tuple[bool, float]:
    """
    Check ticker via yfinance: data exists, avg 30-day volume × close > MIN_VOLUME_INR.
    Returns (valid, avg_volume_inr).
    """
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period="30d")
        if hist.empty or len(hist) < 10:
            return False, 0.0
        avg_volume = hist["Volume"].mean()
        avg_close = hist["Close"].mean()
        avg_inr = float(avg_volume * avg_close)
        return avg_inr >= MIN_VOLUME_INR, avg_inr
    except Exception:
        return False, 0.0


def _check_or_nominate(ticker: str, db: Session) -> bool:
    """Check 30-day cache; on miss, run yfinance gate and cache result."""
    cutoff = datetime.utcnow() - timedelta(days=NOMINATION_TTL_DAYS)
    cached = (db.query(UniverseNomination)
                .filter(UniverseNomination.ticker == ticker,
                        UniverseNomination.validated_at >= cutoff)
                .first())
    if cached is not None:
        return cached.valid

    valid, avg_inr = _yfinance_volume_check(ticker)
    # Upsert
    existing = db.query(UniverseNomination).filter_by(ticker=ticker).first()
    if existing:
        existing.valid = valid
        existing.avg_volume_inr = avg_inr
        existing.validated_at = datetime.utcnow()
    else:
        db.add(UniverseNomination(
            ticker=ticker, valid=valid, avg_volume_inr=avg_inr,
            validated_at=datetime.utcnow(),
        ))
    db.commit()
    return valid


def validate_assets(nodes: list[RippleNode], db: Session) -> list[RippleNode]:
    """
    Filter nodes to those with callable assets.
    Logs hallucinated/invalid hints to ValidationFailure.
    Returns the surviving nodes (with asset_hint guaranteed to be a callable ticker).
    """
    out: list[RippleNode] = []
    for node in nodes:
        hint = node.asset_hint.strip()

        # MCX alias normalization — collapse 'MCX_CRUDE' / 'MCX_WTI' etc. onto the
        # canonical 'MCX_CRUDEOIL' so the rest of the pipeline (price fetch,
        # commodity_emit, ledger) sees only canonical symbols.
        normalized = normalize_mcx(hint)
        if normalized != hint:
            node.asset_hint = normalized
            hint = normalized

        # Path 1: direct universe match
        if is_in_core_universe(hint):
            out.append(node)
            continue

        # Path 2: ticker-shaped → nominate
        if _looks_like_ticker(hint):
            if _check_or_nominate(hint, db):
                out.append(node)
                continue
            db.add(ValidationFailure(asset_hint=hint, reason="failed_nomination"))
            db.commit()
            continue

        # Path 3: natural-language hint — Phase 1 v1 drops these (LLM-resolution comes in Phase 2)
        db.add(ValidationFailure(asset_hint=hint, reason="natural_language_unresolved"))
        db.commit()

    return out
