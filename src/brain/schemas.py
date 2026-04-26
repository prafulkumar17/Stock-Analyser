"""Pydantic models for the cross-asset reasoning brain."""
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


Direction = Literal["BUY", "SELL", "REVERSE"]
TierDepth = Literal[1, 2, 3]
TierConflict = Literal["Confirmed", "News-only", "Conflicted"]
MarketState = Literal["open", "closed", "pre-open", "post-close"]
DataFreshness = Literal["fresh", "from_close", "stale"]


class Article(BaseModel):
    article_id: str = Field(description="sha256(url + title)")
    source: str
    title: str
    url: str
    published_at: str  # ISO-8601; kept as string for source flexibility
    summary: str = ""
    fetched_at: datetime = Field(default_factory=datetime.utcnow)


class RippleNode(BaseModel):
    asset_hint: str = Field(description="Ticker or natural phrase")
    direction: Literal["BUY", "SELL"]
    conviction: float = Field(ge=0.0, le=1.0)
    reasoning: str
    tier: TierDepth
    parent_idx: Optional[int] = Field(
        default=None,
        description="Index of parent in previous tier list (None for tier 1)",
    )


class RippleGraph(BaseModel):
    event: str
    tier_1: list[RippleNode] = Field(default_factory=list)
    tier_2: list[RippleNode] = Field(default_factory=list)
    tier_3: list[RippleNode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _enforce_branching_caps(self) -> "RippleGraph":
        if len(self.tier_1) > 3:
            raise ValueError("tier_1 max 3 nodes (branching cap)")
        # Each tier-1 may have at most 2 tier-2 children → max 6 tier_2
        if len(self.tier_2) > 6:
            raise ValueError("tier_2 max 6 nodes (cap = 3*2)")
        # Each tier-2 may have at most 1 tier-3 child → max 6 tier_3
        if len(self.tier_3) > 6:
            raise ValueError("tier_3 max 6 nodes")
        for n in self.tier_1:
            if n.tier != 1:
                raise ValueError(f"tier_1 node has wrong tier={n.tier}")
        for n in self.tier_2:
            if n.tier != 2:
                raise ValueError(f"tier_2 node has wrong tier={n.tier}")
        for n in self.tier_3:
            if n.tier != 3:
                raise ValueError(f"tier_3 node has wrong tier={n.tier}")
        return self


class NewsSource(BaseModel):
    title: str
    url: str
    source: str


class PerAssetSnapshot(BaseModel):
    fundamental_score: float
    technical_score: float
    trend: str
    rsi: Optional[float] = None
    macd_signal: Optional[str] = None
    decision: Optional[str] = None  # 'BUY' / 'HOLD' / 'SELL' from existing pipeline
    final_score: Optional[float] = None
    # Pass-through of the existing decision_agent's level computations
    recommended_entry: Optional[str] = None
    recommended_stop: Optional[float] = None
    recommended_target: Optional[float] = None
    current_price: Optional[float] = None


class Call(BaseModel):
    # Required (per user spec)
    ticker: str
    direction: Direction
    entry_price: str
    entry_window: str
    stop_loss: Optional[float] = None      # Optional: missing when snapshot has no levels
    target_price: Optional[float] = None
    time_horizon_days: int
    reasoning: str

    # Auditability
    call_id: UUID = Field(default_factory=uuid4)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    tier_depth: TierDepth
    tier_conflict: TierConflict
    conviction: float = Field(ge=0.0, le=1.0)
    ripple_chain: list[str]
    source_news: list[NewsSource]
    per_asset_snapshot: PerAssetSnapshot
    thesis_id: UUID
    emit_market_state: MarketState
    data_freshness: DataFreshness


class Thesis(BaseModel):
    thesis_id: UUID
    asset: str
    direction: Direction
    opened_at: datetime
    expires_at: datetime
    conviction: float
    source_news_ids: list[str]
    status: Literal["open", "reversed", "expired", "closed_target", "closed_stop"]
