"""
Delta-leverage stop_loss / target_price computation for option emission,
plus the pre-trade leg validation that keeps untradeable strikes out of the book.

Why: trade_guard requires every PaperTrade to have explicit stop+target.

The formula converts an underlying move into a *premium* move. Delta maps
underlying POINTS to premium POINTS, so the premium-relative daily move is:

    daily_move_pct = |delta| * ATR% * spot / entry
                     \_______________/   \______/
                      underlying move     leverage
                      in premium points   (premium is small vs spot)

Dropping the `spot / entry` leverage term — as an earlier version of this
module did — understates the band by roughly spot/premium (~135x for an ATM
NIFTY weekly). That produced ~0.8% stops which round-tripped on bid-ask noise:
every option trade closed within +-1.4% of entry.

How to use:
    from src.options.levels import (
        compute_option_levels, default_atr_pct_for_underlying,
        validate_option_leg,
    )
    reason = validate_option_leg(
        snapshot, strike=strike, option_type=option_type,
        reference_spot=spot, strike_interval=strike_interval_for(underlying),
    )
    if reason is not None:
        ...  # skip this leg
    stop, target = compute_option_levels(
        entry=snapshot.premium,
        delta=snapshot.delta,
        underlying_atr_pct=default_atr_pct_for_underlying(underlying),
        underlying_spot=snapshot.underlying_spot,
    )

No-guess rule: when delta, ATR% or spot is missing/zero we return None rather
than falling back to a flat premium ratio. A missing delta means Upstox had no
Greeks for the strike, which means the strike is illiquid — that is a no-trade
signal, not an invitation to book a 50%-stop position. Callers must treat None
as "skip this leg"; `validate_option_leg` catches the same conditions earlier
with a human-readable reason for the rejection summary.
"""
import math
import os
from datetime import date
from typing import Optional

from src.options.chain_fetcher import OptionSnapshot


# Indian risk-free proxy, used only inside the Black-Scholes delta sanity check.
_RISK_FREE_RATE = 0.065

# How far the feed's delta may sit from a Black-Scholes recompute before the
# leg is treated as untrustworthy. Wide on purpose: the recompute assumes a
# flat rate, no dividends and calendar-day expiry, so a few points of routine
# disagreement is expected and only gross errors should trip it.
# Set OPTION_DELTA_TOLERANCE=0 to disable the check.
DELTA_TOLERANCE = float(os.getenv("OPTION_DELTA_TOLERANCE", "0.25"))


# Band width as a multiple of one daily 1-sigma premium move.
# 0.5 / 1.0 gives a 1:2 risk-reward at every moneyness: a half-day adverse
# move stops out, a full-day favourable move takes profit.
_STOP_MULTIPLIER = 0.5
_TARGET_MULTIPLIER = 1.0

# Floor stop at 10% of entry so pathological inputs (huge ATR, |delta|=1 on a
# cheap leg) don't drive the stop to zero or negative — premiums never go below 0.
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
    underlying_spot: Optional[float] = None,
) -> Optional[tuple[float, float]]:
    """
    Return (stop_loss, target_price) for an option position, or None when the
    inputs can't support a real calculation.

        daily_move_pct = |delta| * ATR% * spot / entry
        stop   = entry * (1 - 0.5 * daily_move_pct), floored at entry * 0.10
        target = entry * (1 + 1.0 * daily_move_pct)

    Returns None if entry, delta, ATR% or spot is missing or zero — see the
    no-guess rule in the module docstring.
    """
    if entry <= 0:
        return None
    if not delta or not underlying_atr_pct or not underlying_spot:
        return None

    daily_move_pct = abs(delta) * underlying_atr_pct * underlying_spot / entry

    stop = max(
        entry * (1.0 - _STOP_MULTIPLIER * daily_move_pct),
        entry * _MIN_STOP_RATIO,
    )
    target = entry * (1.0 + _TARGET_MULTIPLIER * daily_move_pct)
    return stop, target


def black_scholes_delta(
    spot: float,
    strike: float,
    option_type: str,
    iv_pct: Optional[float],
    dte_days: Optional[int],
    rate: float = _RISK_FREE_RATE,
) -> Optional[float]:
    """
    Textbook Black-Scholes delta, used only to sanity-check the feed's value.

    `iv_pct` is implied volatility as Upstox reports it — a percentage, so
    11.47 means 11.47%. Returns None when the inputs can't support a
    calculation (no IV, expired, non-positive spot/strike).

    This is deliberately approximate: it assumes a flat risk-free rate, no
    dividend yield, and calendar-day time to expiry. It will not reproduce the
    broker's delta to three decimals, and it isn't meant to — it exists to
    catch a delta that is grossly wrong, not to replace the feed.
    """
    if spot <= 0 or strike <= 0 or not iv_pct or not dte_days or dte_days <= 0:
        return None
    sigma = iv_pct / 100.0
    if sigma <= 0:
        return None
    t = dte_days / 365.0
    d1 = ((math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * t)
          / (sigma * math.sqrt(t)))
    n_d1 = 0.5 * (1.0 + math.erf(d1 / math.sqrt(2.0)))
    return n_d1 if option_type == "CE" else n_d1 - 1.0


def intrinsic_value(strike: float, option_type: str, spot: float) -> float:
    """Exercise value of the option right now. Zero when out of the money."""
    if option_type == "CE":
        return max(spot - strike, 0.0)
    return max(strike - spot, 0.0)


def validate_option_leg(
    snapshot: Optional[OptionSnapshot],
    *,
    strike: float,
    option_type: str,
    reference_spot: Optional[float] = None,
    strike_interval: Optional[int] = None,
    expiry: Optional[date] = None,
    today: Optional[date] = None,
) -> Optional[str]:
    """
    Return None if this leg is tradeable, else a short reason for the skip.

    Rejects, in order:
      - no snapshot / non-positive premium — nothing to price against
      - delta missing or zero — Upstox zeroes Greeks on illiquid strikes
      - no underlying spot on the chain row — can't sanity-check the quote
      - premium below intrinsic — arbitrage-impossible, so the LTP is stale
        (typical for deep-ITM strikes that haven't traded today)
      - chain spot more than one strike interval from `reference_spot` — the
        strike was picked off a stale quote, so it isn't the ATM strike we
        intended. Only checked when both args are supplied.
    """
    if snapshot is None:
        return "no snapshot"
    if snapshot.premium is None or snapshot.premium <= 0:
        return "non-positive premium"
    if not snapshot.delta:
        return "no delta on chain (illiquid strike)"

    chain_spot = snapshot.underlying_spot
    if not chain_spot:
        return "no underlying spot on chain"

    intrinsic = intrinsic_value(strike, option_type, chain_spot)
    if snapshot.premium < intrinsic:
        return (f"premium {snapshot.premium:.2f} below intrinsic "
                f"{intrinsic:.2f} (stale quote)")

    if reference_spot and strike_interval:
        drift = abs(chain_spot - reference_spot)
        if drift > strike_interval:
            return (f"spot disagreement: strike picked at {reference_spot:.2f}, "
                    f"chain says {chain_spot:.2f} (drift {drift:.2f})")

    if DELTA_TOLERANCE > 0 and expiry is not None:
        dte = (expiry - (today or date.today())).days
        theoretical = black_scholes_delta(
            chain_spot, strike, option_type, snapshot.iv, dte,
        )
        if theoretical is not None:
            gap = abs(snapshot.delta - theoretical)
            if gap > DELTA_TOLERANCE:
                return (f"delta {snapshot.delta:.4f} disagrees with "
                        f"Black-Scholes {theoretical:.4f} (gap {gap:.4f})")

    return None
