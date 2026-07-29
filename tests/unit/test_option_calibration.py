"""Calibrating the option stop/target multipliers against realised excursions."""
from datetime import datetime

import pytest

from src.analysis.option_calibration import MIN_TRADES, calibrate
from src.data.database import PaperTrade


def _closed(*, entry=150.0, daily_move=0.80, mfe_units, mae_units,
            status="closed_stop", qty=100.0, stop_mult=0.5):
    """A closed option trade whose stop encodes `daily_move`, and whose
    excursions are expressed in multiples of that daily move."""
    stop = entry * (1 - stop_mult * daily_move)
    move_inr = entry * daily_move * qty
    return PaperTrade(
        trade_id="t", call_id="c", ticker="NIFTY-24000-CE", direction="BUY",
        asset_class="option", status=status, entry_price=entry, quantity=qty,
        notional_inr=entry * qty, stop_loss=stop,
        target_price=entry * (1 + daily_move),
        mfe_inr=mfe_units * move_inr, mae_inr=mae_units * move_inr,
        realized_pnl_inr=(1.0 if status == "closed_target" else -1.0),
        opened_at=datetime.utcnow(),
    )


def test_refuses_to_recommend_on_thin_data():
    result = calibrate([_closed(mfe_units=0.5, mae_units=-0.2) for _ in range(5)])
    assert result.n == 5
    assert result.enough_data is False
    assert result.suggested_stop_mult is None
    assert result.suggested_target_mult is None


def test_suggested_target_is_the_median_realised_favourable_excursion():
    """If the typical trade only ever reaches 0.6 daily moves in profit,
    asking for 1.0 leaves most winners unfilled."""
    trades = [_closed(mfe_units=0.6, mae_units=-0.2) for _ in range(MIN_TRADES)]
    result = calibrate(trades)
    assert result.enough_data is True
    assert result.suggested_target_mult == pytest.approx(0.6, abs=0.01)


def test_suggested_stop_keeps_most_eventual_winners_alive():
    """Winners that dipped 0.3 daily moves against us before working must not
    be stopped out — so the stop belongs just beyond that."""
    winners = [_closed(mfe_units=1.2, mae_units=-0.3, status="closed_target")
               for _ in range(MIN_TRADES)]
    result = calibrate(winners)
    assert result.suggested_stop_mult == pytest.approx(0.3, abs=0.05)


def test_trades_with_a_floored_stop_are_excluded():
    """A stop pinned at the 10% floor doesn't encode the daily move, so the
    inversion would produce a garbage number."""
    good = [_closed(mfe_units=0.6, mae_units=-0.2) for _ in range(MIN_TRADES)]
    floored = _closed(mfe_units=99.0, mae_units=-99.0)
    floored.stop_loss = floored.entry_price * 0.10
    result = calibrate(good + [floored])
    assert result.n == MIN_TRADES
    assert result.suggested_target_mult == pytest.approx(0.6, abs=0.01)


def test_trades_without_excursions_are_excluded():
    """Everything closed before the excursion tracking existed."""
    legacy = _closed(mfe_units=0.5, mae_units=-0.2)
    legacy.mfe_inr = None
    legacy.mae_inr = None
    assert calibrate([legacy]).n == 0


def test_outcome_mix_is_reported():
    trades = ([_closed(mfe_units=1.2, mae_units=-0.2, status="closed_target")] * 6
              + [_closed(mfe_units=0.3, mae_units=-0.6, status="closed_stop")] * 3
              + [_closed(mfe_units=0.4, mae_units=-0.3, status="closed_theta")])
    result = calibrate(trades)
    assert result.outcome_counts["closed_target"] == 6
    assert result.outcome_counts["closed_stop"] == 3
    assert result.outcome_counts["closed_theta"] == 1


def test_empty_input_is_handled():
    result = calibrate([])
    assert result.n == 0
    assert result.enough_data is False
    assert result.suggested_stop_mult is None
