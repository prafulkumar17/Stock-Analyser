"""closed_trail is a rule the strategy follows, so it belongs in the scorecard.

Contrast with closed_manual, closed_model_reset and closed_reverse_bugfix, which
are deliberately excluded — a hand-picked or repair exit says nothing about
whether the strategy works.
"""
from src.analysis.performance_report import CLOSED_STATUSES


def test_closed_trail_counts_towards_the_scorecard():
    assert "closed_trail" in CLOSED_STATUSES


def test_repair_and_manual_exits_stay_excluded():
    assert "closed_manual" not in CLOSED_STATUSES
    assert "closed_model_reset" not in CLOSED_STATUSES
    assert "closed_reverse_bugfix" not in CLOSED_STATUSES
