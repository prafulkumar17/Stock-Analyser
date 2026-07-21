"""
Greek-aware stop_loss / target_price computation for option emission.

Why: trade_guard requires every PaperTrade to have explicit stop+target.
Option openers used to hardcode None and rely on a flat 0.5/2.0 premium
ratio inside evaluate_exit_option. Now we promote those to per-trade
absolute levels at emission time, with the formula informed by the
option's delta and the underlying's typical daily move (ATR%).

How to use:
    from src.options.levels import compute_option_levels, default_atr_pct_for_underlying
    stop, target = compute_option_levels(
        entry=premium,
        delta=snapshot.delta,
        underlying_atr_pct=default_atr_pct_for_underlying(call.option_underlying),
    )

Fallback rule: if delta or ATR% is missing/zero, we fall back to the
existing flat 0.5/2.0 ratio so the guard still passes and behavior
matches the legacy evaluate_exit_option logic for that trade.
"""
from typing import Optional


# Multipliers chosen so that for delta=0.5 + ATR=1% we get a ~0.75%/1.25% premium
# band, scaling up with both delta and underlying volatility.
_STOP_MULTIPLIER = 1.5
_TARGET_MULTIPLIER = 2.5

# Fallback ratio when greeks/ATR are unavailable — matches the historical
# OPTION_STOP_RATIO / OPTION_TARGET_RATIO constants in ledger_helpers.
_FALLBACK_STOP_RATIO = 0.5
_FALLBACK_TARGET_RATIO = 2.0

# Floor stop at 10% of entry so pathological inputs (huge ATR, |delta|=1)
# don't drive the stop to zero or negative — premiums never go below 0.
_MIN_STOP_RATIO = 0.10

# Typical daily ATR as a fraction of spot, per underlying. These are
# educated defaults; if the system later wires real ATR fetching for
# indices/commodities, that should override these.
_DEFAULT_ATR_PCT: dict[str, float] = {
    "NIFTY": 0.010,
    "BANKNIFTY": 0.013,
    "MCX_CRUDEOIL": 0.025,
    "MCX_CRUDEOILM": 0.025,
    "MCX_GOLD": 0.008,
    "MCX_GOLDM": 0.008,
    "MCX_SILVER": 0.015,
    "MCX_COPPER": 0.015,
}
_UNKNOWN_ATR_PCT = 0.015


def default_atr_pct_for_underlying(underlying: Optional[str]) -> float:
    """Return a sensible default daily-ATR% for `underlying`."""
    if not underlying:
        return _UNKNOWN_ATR_PCT
    return _DEFAULT_ATR_PCT.get(underlying, _UNKNOWN_ATR_PCT)


def compute_option_levels(
    entry: float,
    delta: Optional[float],
    underlying_atr_pct: Optional[float],
) -> tuple[float, float]:
    """
    Return (stop_loss, target_price) for an option position.

    Greek-aware:
        stop   = entry * (1 - 1.5 * ATR% * |delta|), floored at entry * 0.10
        target = entry * (1 + 2.5 * ATR% * |delta|)

    Fallback to flat ratio (entry * 0.5, entry * 2.0) when delta or ATR%
    is missing/zero — preserves the legacy exit behavior for trades
    where we can't compute the greek-aware version.
    """
    if entry <= 0:
        return 0.0, 0.0

    if not delta or not underlying_atr_pct:
        return entry * _FALLBACK_STOP_RATIO, entry * _FALLBACK_TARGET_RATIO

    abs_delta = abs(delta)
    stop_pct = _STOP_MULTIPLIER * underlying_atr_pct * abs_delta
    target_pct = _TARGET_MULTIPLIER * underlying_atr_pct * abs_delta

    stop = max(entry * (1.0 - stop_pct), entry * _MIN_STOP_RATIO)
    target = entry * (1.0 + target_pct)
    return stop, target
