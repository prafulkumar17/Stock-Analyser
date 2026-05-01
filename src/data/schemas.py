"""
Pydantic models for structured outputs across the stock research system.
Used by agents, API routes, and the orchestrator.
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum


class RecommendationType(str, Enum):
    BUY = "BUY"
    HOLD = "HOLD"
    SELL = "SELL"


class TechnicalAnalysis(BaseModel):
    """Output of the Technical Analysis Agent."""
    trend: str = Field(description="Bullish, Bearish, or Sideways")
    score: float = Field(ge=0, le=10, description="Technical score 0-10")
    rsi: Optional[float] = Field(default=None, description="RSI (14-period)")
    macd_signal: Optional[str] = Field(default=None, description="Bullish crossover / Bearish crossover / Neutral")
    sma_50: Optional[float] = None
    sma_200: Optional[float] = None
    bollinger_upper: Optional[float] = None
    bollinger_lower: Optional[float] = None
    atr: Optional[float] = Field(default=None, description="Average True Range")
    volume_trend: Optional[str] = None
    support: Optional[float] = None
    resistance: Optional[float] = None


class FundamentalAnalysis(BaseModel):
    """Output of the Fundamental Analysis Agent."""
    score: float = Field(ge=0, le=10, description="Fundamental score 0-10")
    pe_ratio: Optional[float] = None
    revenue_growth: Optional[float] = None
    net_profit_growth: Optional[float] = None
    roe: Optional[float] = Field(default=None, description="Return on Equity")
    debt_to_equity: Optional[float] = None
    free_cash_flow: Optional[float] = None
    operating_margin: Optional[float] = None
    promoter_holding: Optional[float] = None
    institutional_holding: Optional[float] = None
    summary: str = Field(default="", description="LLM-generated fundamental summary")


class TrendAnalysis(BaseModel):
    """Output of the Trend Analysis Agent."""
    cagr_5y: Optional[float] = Field(default=None, description="5-year CAGR percentage")
    historical_volatility: Optional[float] = None
    max_drawdown: Optional[float] = None
    trend_direction: str = Field(default="unknown", description="Uptrend / Downtrend / Sideways")
    trend_strength: Optional[str] = Field(default=None, description="Strong / Moderate / Weak")
    summary: str = Field(default="", description="LLM-generated trend summary")


class NewsSentiment(BaseModel):
    """Output of the News Analysis Agent."""
    sentiment: str = Field(description="Bullish / Bearish / Neutral")
    score: float = Field(ge=0, le=10, description="News sentiment score 0-10")
    positive_count: int = 0
    negative_count: int = 0
    neutral_count: int = 0
    key_headlines: List[str] = Field(default_factory=list)
    catalysts: List[str] = Field(default_factory=list, description="Key events driving sentiment")
    summary: str = Field(default="", description="LLM-generated news summary")


class Recommendation(BaseModel):
    """Output of the Decision Agent."""
    decision: RecommendationType
    confidence: float = Field(ge=0, le=100, description="Confidence percentage")
    entry_price: Optional[str] = Field(default=None, description="Suggested entry range")
    stop_loss: Optional[float] = None
    target_price: Optional[float] = None
    reasoning: str = Field(default="", description="LLM-generated reasoning")
    final_score: float = Field(ge=0, le=10, description="Weighted aggregate score")


class ResearchBrief(BaseModel):
    """Output of the Research Agent — post-decision Moneycontrol research."""
    moneycontrol_news: List[dict] = Field(default_factory=list, description="Relevant Moneycontrol news articles")
    mc_price_data: Optional[dict] = Field(default=None, description="Moneycontrol price data if available")
    key_developments: List[str] = Field(default_factory=list, description="Key recent developments")
    risks: List[str] = Field(default_factory=list, description="Key risks for the investor")
    research_summary: str = Field(default="", description="LLM-synthesized research brief")


class CompanyOverview(BaseModel):
    """Basic company info."""
    ticker: str
    name: str = "Unknown"
    industry: str = "Unknown"
    sector: str = "Unknown"
    market_cap: Optional[float] = None


class StockReport(BaseModel):
    """Complete stock analysis report — the top-level output."""
    company: CompanyOverview
    technical: TechnicalAnalysis
    fundamental: FundamentalAnalysis
    trend: TrendAnalysis
    news: NewsSentiment
    recommendation: Recommendation
    research: Optional[ResearchBrief] = Field(default=None, description="Post-decision Moneycontrol research (BUY/SELL only)")


class MCXSymbolConfig(BaseModel):
    """Per-symbol commodity configuration."""
    name: str
    instrument_key_active: str = Field(description="Upstox instrument_key for the active near-month contract")
    instrument_key_previous: Optional[str] = Field(default=None, description="Upstox instrument_key for the previous contract")
    lot_size: int = Field(gt=0)
    lot_unit: str = Field(description="grams, kg, barrels, mmBtu, bales, ...")
    tick_size: float = Field(gt=0)
    tick_value_inr: float = Field(gt=0)
    expiry_cycle: str = Field(default="monthly")
    trading_hours_ist: List[str] = Field(default_factory=lambda: ["09:00", "23:30"])
    primary_macro_drivers: List[str] = Field(min_length=1)
    news_keywords: List[str] = Field(min_length=1)
    correlated_assets: List[str] = Field(default_factory=list)
