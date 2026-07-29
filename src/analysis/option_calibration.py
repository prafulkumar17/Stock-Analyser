"""
Calibrate the option stop/target multipliers against what trades actually did.

levels._STOP_MULTIPLIER / _TARGET_MULTIPLIER (0.5 / 1.0) express the band as a
fraction of one daily 1-sigma premium move. They were chosen from first
principles, not fitted to outcomes. This module fits them.

Method — everything is expressed in "daily moves", the unit the multipliers use:

    the stop stored at entry encodes the daily move it was sized from:
        stop = entry * (1 - STOP_MULT * daily)   =>   daily = (1 - stop/entry) / STOP_MULT

    MFE / MAE (recorded per mark by ledger_helpers._update_excursion) then
    convert to the same unit:
        mfe_units = (mfe_inr / qty) / (entry * daily)

    suggested target = median MFE across all trades
        i.e. what a typical trade actually reaches. Asking for materially more
        than this leaves most winners unfilled.

    suggested stop = the 90th percentile of |MAE| among eventual winners
        i.e. how far the trades that ultimately worked were allowed to go
        against us first. A stop inside this distance cuts real winners.

Refuses to recommend below MIN_TRADES samples — with a handful of trades the
percentiles are noise, and a confidently-wrong multiplier is worse than the
first-principles one.
"""
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional

from src.data.database import PaperTrade
from src.options.levels import _STOP_MULTIPLIER, _TARGET_MULTIPLIER


# Below this the percentiles are noise rather than signal.
MIN_TRADES = 30

# Keep this share of eventual winners alive when sizing the stop.
_WINNER_SURVIVAL_QUANTILE = 0.90

# A stop at/below this ratio of entry was clamped by levels._MIN_STOP_RATIO,
# so it no longer encodes the daily move and can't be inverted.
_FLOOR_GUARD = 0.1001


@dataclass
class Calibration:
    """Fitted multipliers plus the evidence behind them."""
    n: int = 0
    enough_data: bool = False
    current_stop_mult: float = _STOP_MULTIPLIER
    current_target_mult: float = _TARGET_MULTIPLIER
    suggested_stop_mult: Optional[float] = None
    suggested_target_mult: Optional[float] = None
    median_mfe_units: Optional[float] = None
    median_mae_units: Optional[float] = None
    n_winners: int = 0
    outcome_counts: Counter = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)


def _quantile(values: list[float], q: float) -> Optional[float]:
    """Linear-interpolated quantile. No numpy dependency needed."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _daily_move_pct(trade: PaperTrade) -> Optional[float]:
    """Recover the daily move the stop was sized from, or None if unusable."""
    entry, stop = trade.entry_price, trade.stop_loss
    if not entry or not stop or entry <= 0:
        return None
    ratio = stop / entry
    if ratio <= _FLOOR_GUARD:      # clamped by the minimum-stop floor
        return None
    daily = (1.0 - ratio) / _STOP_MULTIPLIER
    return daily if daily > 0 else None


def calibrate(trades: Iterable[PaperTrade]) -> Calibration:
    """Fit stop/target multipliers from closed option trades with excursions."""
    result = Calibration()
    mfe_units: list[float] = []
    winner_mae_units: list[float] = []
    mae_units: list[float] = []

    for t in trades:
        if t.mfe_inr is None or t.mae_inr is None or not t.quantity:
            continue
        daily = _daily_move_pct(t)
        if daily is None:
            continue
        move_inr = t.entry_price * daily * t.quantity
        if move_inr <= 0:
            continue

        result.n += 1
        result.outcome_counts[t.status] += 1
        mfe = t.mfe_inr / move_inr
        mae = t.mae_inr / move_inr
        mfe_units.append(mfe)
        mae_units.append(mae)
        if (t.realized_pnl_inr or 0) > 0:
            result.n_winners += 1
            winner_mae_units.append(abs(mae))

    if result.n == 0:
        result.notes.append("no closed option trades with recorded excursions")
        return result

    result.median_mfe_units = _quantile(mfe_units, 0.5)
    result.median_mae_units = _quantile(mae_units, 0.5)

    if result.n < MIN_TRADES:
        result.notes.append(
            f"{result.n} trades is below the {MIN_TRADES} needed to fit "
            f"multipliers; keeping the current values"
        )
        return result

    result.enough_data = True
    result.suggested_target_mult = result.median_mfe_units

    if winner_mae_units:
        result.suggested_stop_mult = _quantile(
            winner_mae_units, _WINNER_SURVIVAL_QUANTILE)
    else:
        result.notes.append(
            "no winning trades yet — cannot size a stop that preserves winners")

    return result
