"""
The trail floor: how much of a position's peak gain it is allowed to give back.

Every exit level in the system used to be computed once at open and never
revised. Across 374 closed trades the book reached +1,13,239 in peak unrealized
profit and booked -16,854. The fixed target captured 83% of its peak; every
other exit path captured essentially nothing.

Two tiers, both derived from mfe_inr (already maintained on every mark, already
stored as direction-aware P&L in rupees):

    tier 1  breakeven  armed at peak >= be_arm_pct of notional -> floor 0
    tier 2  trail      armed at peak >= arm_pct    of notional -> floor mfe*keep

The floor is the max of whichever tiers are armed.
"""
import pytest

from src.notifier.trail import trail_floor_inr


# Equity defaults, used unless a test is specifically about other values.
BE, ARM, KEEP = 0.5, 1.0, 60.0


def test_no_tier_armed_below_breakeven_threshold():
    """Peak of 0.3% on a 10,000 position is below the 0.5% breakeven arm."""
    assert trail_floor_inr(30.0, 10000.0, BE, ARM, KEEP) is None


def test_breakeven_arms_exactly_at_threshold():
    """0.5% of 10,000 is 50. At exactly the threshold the tier is armed."""
    assert trail_floor_inr(50.0, 10000.0, BE, ARM, KEEP) == 0.0


def test_breakeven_only_between_the_two_thresholds():
    """Peak 0.8% — past breakeven, short of the 1.0% trail arm."""
    assert trail_floor_inr(80.0, 10000.0, BE, ARM, KEEP) == 0.0


def test_trail_arms_exactly_at_threshold():
    """1.0% of 10,000 is 100; keep 60% of the peak gain."""
    assert trail_floor_inr(100.0, 10000.0, BE, ARM, KEEP) == pytest.approx(60.0)


def test_trail_supersedes_breakeven_once_armed():
    """Both tiers armed at peak 3%; the trail floor (180) is the binding one."""
    assert trail_floor_inr(300.0, 10000.0, BE, ARM, KEEP) == pytest.approx(180.0)


def test_floor_is_the_max_of_armed_tiers():
    """A keep so low the trail floor falls under breakeven — breakeven wins.

    Guards against a config where KEEP is set near zero: the floor must never
    drop below breakeven once the breakeven tier has armed.
    """
    assert trail_floor_inr(100.0, 10000.0, BE, ARM, keep_pct=0.0) == 0.0


def test_none_mfe_is_rejected():
    """Trades predating excursion tracking (15 option rows) have mfe NULL."""
    assert trail_floor_inr(None, 10000.0, BE, ARM, KEEP) is None


def test_zero_and_none_notional_are_rejected():
    """No denominator for peak_pct — cannot arm anything."""
    assert trail_floor_inr(100.0, 0.0, BE, ARM, KEEP) is None
    assert trail_floor_inr(100.0, None, BE, ARM, KEEP) is None


def test_never_green_is_rejected():
    """A position that only ever lost has no gain to protect; the hard stop
    owns that trade. Without this guard a negative mfe would produce a floor
    ABOVE the current P&L and close every losing position instantly."""
    assert trail_floor_inr(-500.0, 10000.0, BE, ARM, KEEP) is None
    assert trail_floor_inr(0.0, 10000.0, BE, ARM, KEEP) is None


def test_breakeven_tier_disabled_with_zero():
    """be_arm=0 disables tier 1; the trail still arms at 1%."""
    assert trail_floor_inr(80.0, 10000.0, 0.0, ARM, KEEP) is None
    assert trail_floor_inr(100.0, 10000.0, 0.0, ARM, KEEP) == pytest.approx(60.0)


def test_trail_tier_disabled_with_zero():
    """arm=0 disables tier 2; breakeven still arms at 0.5%."""
    assert trail_floor_inr(300.0, 10000.0, BE, 0.0, KEEP) == 0.0


def test_both_tiers_disabled_returns_none():
    assert trail_floor_inr(300.0, 10000.0, 0.0, 0.0, KEEP) is None


def test_option_defaults_need_a_much_larger_move():
    """Option premium moves ~80x the underlying's percentage move, so a 1% arm
    would trigger on noise. At option defaults, 1% of notional arms nothing."""
    assert trail_floor_inr(100.0, 10000.0, 5.0, 10.0, 50.0) is None
    assert trail_floor_inr(1000.0, 10000.0, 5.0, 10.0, 50.0) == pytest.approx(500.0)


def test_keep_pct_above_100_is_clamped_to_100():
    """TRAIL_KEEP_PCT=600 (fat-fingered from 60 in a hand-edited .env) must
    not push the floor above mfe_inr. Without the clamp, floor = mfe*6.0
    would exceed the running peak, and since pnl_now can never exceed
    mfe_inr, pnl_now <= floor becomes true the instant tier 2 arms — the
    trail would silently exit immediately on arming instead of giving back
    (100-keep)% of the peak."""
    assert trail_floor_inr(300.0, 10000.0, BE, ARM, keep_pct=600.0) == pytest.approx(300.0)


def test_negative_keep_pct_is_clamped_to_zero():
    """A negative keep_pct must floor at 0, behaving as pure breakeven rather
    than producing a negative floor."""
    assert trail_floor_inr(300.0, 10000.0, BE, ARM, keep_pct=-20.0) == 0.0
