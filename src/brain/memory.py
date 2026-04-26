"""
Memory module: per-asset cooldown checks and open-thesis tracking.

The brain consults this module before emitting a new call (cooldown)
and the reverse_trigger module consults it to find opposite-direction
open theses.
"""
import json
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from src.brain.schemas import Direction
from src.data.database import ActiveThesis


COOLDOWN_HOURS = 24


def is_under_cooldown(asset: str, direction: Direction, db: Session) -> bool:
    """True iff there's an open thesis for (asset, direction) opened within COOLDOWN_HOURS."""
    cutoff = datetime.utcnow() - timedelta(hours=COOLDOWN_HOURS)
    row = (db.query(ActiveThesis)
             .filter(ActiveThesis.asset == asset,
                     ActiveThesis.direction == direction,
                     ActiveThesis.status == "open",
                     ActiveThesis.opened_at >= cutoff)
             .first())
    return row is not None


def find_open_thesis_opposite(asset: str, new_direction: Direction, db: Session) -> Optional[ActiveThesis]:
    """Return an open thesis on `asset` whose direction is opposite to `new_direction`."""
    opposite = "SELL" if new_direction == "BUY" else "BUY"
    return (db.query(ActiveThesis)
              .filter(ActiveThesis.asset == asset,
                      ActiveThesis.direction == opposite,
                      ActiveThesis.status == "open")
              .first())


def open_thesis(
    asset: str,
    direction: Direction,
    time_horizon_days: int,
    conviction: float,
    source_news_ids: list[str],
    db: Session,
) -> str:
    """Create a new open thesis. Returns the thesis_id."""
    tid = str(uuid4())
    now = datetime.utcnow()
    db.add(ActiveThesis(
        thesis_id=tid, asset=asset, direction=direction,
        opened_at=now,
        expires_at=now + timedelta(days=time_horizon_days),
        conviction=conviction,
        source_news_ids_json=json.dumps(source_news_ids),
        status="open",
    ))
    db.commit()
    return tid


def close_thesis(thesis_id: str, status: str, closed_by_call_id: str, db: Session) -> None:
    """Mark a thesis as closed (status: 'reversed' / 'expired' / 'closed_target' / 'closed_stop')."""
    row = db.query(ActiveThesis).filter_by(thesis_id=thesis_id).first()
    if row is None:
        return
    row.status = status
    row.closed_at = datetime.utcnow()
    row.closed_by_call_id = closed_by_call_id
    db.commit()
