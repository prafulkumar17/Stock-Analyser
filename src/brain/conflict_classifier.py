"""
Conflict classifier — pure rule mapping (news_direction, snapshot) → bucket.

Buckets:
- "Confirmed":  news + technicals agree
- "News-only":  technicals neutral
- "Conflicted": news + technicals disagree
"""
from src.brain.schemas import RippleNode, PerAssetSnapshot, TierConflict


def _decision_polarity(snapshot: PerAssetSnapshot) -> str:
    """
    Reduce snapshot to BUY / SELL / NEUTRAL.

    Prefer the explicit decision string if present; otherwise fall back to
    final_score buckets (≥6 = BUY, ≤4 = SELL, else NEUTRAL).
    """
    if snapshot.decision == "BUY":
        return "BUY"
    if snapshot.decision == "SELL":
        return "SELL"
    if snapshot.decision == "HOLD":
        return "NEUTRAL"

    # Score-based fallback
    score = snapshot.final_score
    if score is None:
        return "NEUTRAL"
    if score >= 6.0:
        return "BUY"
    if score <= 4.0:
        return "SELL"
    return "NEUTRAL"


def classify(node: RippleNode, snapshot: PerAssetSnapshot) -> TierConflict:
    polarity = _decision_polarity(snapshot)
    if polarity == "NEUTRAL":
        return "News-only"
    if polarity == node.direction:
        return "Confirmed"
    return "Conflicted"
