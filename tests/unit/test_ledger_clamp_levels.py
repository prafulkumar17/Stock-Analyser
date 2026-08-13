"""Stop/target clamp: cap width off the fill, keep tighter brain levels."""
import pytest

from src.notifier.ledger import _clamp_levels


def test_buy_wide_stop_clamps_to_max():
    # fill 500, stop 460 (-8%) clamps to -3% -> 485
    stop, target = _clamp_levels("BUY", 500.0, 460.0, 550.0)
    assert stop == pytest.approx(485.0)   # 500 * (1 - 0.03)


def test_buy_wide_target_clamps_to_max():
    # fill 500, target 550 (+10%) clamps to +6% -> 530
    stop, target = _clamp_levels("BUY", 500.0, 460.0, 550.0)
    assert target == pytest.approx(530.0)  # 500 * (1 + 0.06)


def test_buy_tighter_levels_pass_through():
    # stop 490 (-2%) and target 510 (+2%) are within caps -> unchanged
    stop, target = _clamp_levels("BUY", 500.0, 490.0, 510.0)
    assert stop == pytest.approx(490.0)
    assert target == pytest.approx(510.0)


def test_buy_sub_min_stop_floored():
    # stop 499 (-0.2%) is below the 1% floor -> pushed to -1% -> 495
    stop, _ = _clamp_levels("BUY", 500.0, 499.0, 520.0)
    assert stop == pytest.approx(495.0)   # 500 * (1 - 0.01)


def test_sell_orientation_mirrored():
    # SELL: stop above fill, target below. fill 500, stop 560 (+12%) -> +3% = 515;
    # target 450 (-10%) -> -6% = 470
    stop, target = _clamp_levels("SELL", 500.0, 560.0, 450.0)
    assert stop == pytest.approx(515.0)
    assert target == pytest.approx(470.0)


def test_reverse_is_clamped_like_a_short():
    """REVERSE flips a long thesis, so it clamps short-shaped — same as SELL.

    This previously asserted the levels were left untouched, which is how 77
    REVERSE positions came to carry a stop BELOW entry on a short.
    """
    stop, target = _clamp_levels("REVERSE", 500.0, 560.0, 450.0)
    assert stop == pytest.approx(515.0)
    assert target == pytest.approx(470.0)


def test_non_directional_direction_untouched():
    stop, target = _clamp_levels("HOLD", 500.0, 460.0, 550.0)
    assert stop == 460.0 and target == 550.0
