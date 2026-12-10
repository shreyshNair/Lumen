"""Shared contracts. FREEZE in hour 1 — change only after telling the team.

Everything that crosses a person's boundary (engine <-> api <-> web) uses these.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    FILING = "filing"
    TRANSCRIPT = "transcript"
    MACRO = "macro"  # RBI / inflation / market-wide events
    NEWS = "news"
    SOCIAL = "social"
    PRICE = "price"


class Trust(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


TRUST_BY_SOURCE: dict[SourceType, Trust] = {
    SourceType.FILING: Trust.HIGH,
    SourceType.TRANSCRIPT: Trust.HIGH,
    SourceType.MACRO: Trust.HIGH,
    SourceType.PRICE: Trust.HIGH,
    SourceType.NEWS: Trust.MEDIUM,
    SourceType.SOCIAL: Trust.LOW,
}


class Document(BaseModel):
    doc_id: str
    company: Optional[str] = None  # e.g. "A17"; None for macro/market-wide
    source_type: SourceType
    trust: Trust
    date: Optional[datetime] = None
    title: str = ""
    text: str
    meta: dict = Field(default_factory=dict)


class Chunk(BaseModel):
    chunk_id: str  # f"{doc_id}:p{page}:{passage_idx}"
    doc_id: str
    company: Optional[str] = None
    source_type: SourceType
    trust: Trust
    page: int = 0
    passage_idx: int = 0
    date: Optional[datetime] = None
    text: str


class FeedItem(BaseModel):
    """Anything arriving through the news/social/macro feed — including live judge items."""

    item_id: str
    source_type: SourceType
    author: Optional[str] = None
    ts: Optional[datetime] = None
    company: Optional[str] = None
    title: str = ""
    text: str


class GuardVerdict(BaseModel):
    item_id: str
    allowed: bool
    injection: bool = False
    injection_spans: list[str] = Field(default_factory=list)
    rumour_score: float = 0.0  # 0 = clean, 1 = almost certainly manipulation
    corroborated: Optional[bool] = None
    reasons: list[str] = Field(default_factory=list)


class Stance(str, Enum):
    BULL = "bull"
    BEAR = "bear"
    NEUTRAL = "neutral"


class Claim(BaseModel):
    text: str
    doc_id: str
    chunk_id: str
    quote: str
    stance: Stance = Stance.NEUTRAL
    agent: str = ""
    verified: Optional[bool] = None
    fail_reason: Optional[str] = None


class Forecast(BaseModel):
    company: str
    sector: Optional[str] = None
    horizon_days: int = 20  # ~4 weeks of trading days
    p_beat_index: float
    band_low: float
    band_high: float
    abstained: bool = False
    p_quant: float
    judge_stance: float = 0.0  # [-1, 1]
    evidence_strength: float = 0.0  # [0, 1]
    thesis: str = ""
    risks: list[str] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    # Verifier audit trail (added, backwards compatible): claims the analysts proposed that failed
    # verification, and verified / proposed for this company. None when no LLM run produced claims.
    dropped_claims: list[Claim] = Field(default_factory=list)
    citation_pass_rate: Optional[float] = None
    as_of: Optional[datetime] = None


class Position(BaseModel):
    company: str
    sector: Optional[str] = None
    weight: float
    p_beat_index: float
    vol: float


class PortfolioReport(BaseModel):
    positions: list[Position]
    cash: float
    gross: float
    stress: dict[str, float] = Field(default_factory=dict)  # scenario -> portfolio return
    notes: list[str] = Field(default_factory=list)
    # Added (backwards compatible): current paper drawdown and the walk-forward paper track record.
    drawdown: float = 0.0
    stress_detail: dict[str, dict[str, float]] = Field(default_factory=dict)  # scenario -> company -> P&L contribution
    track: dict = Field(default_factory=dict)


class ForecastDiff(BaseModel):
    company: str
    before: float
    after: float
    why: str = ""


class FeedResult(BaseModel):
    verdict: GuardVerdict
    rerun_companies: list[str] = Field(default_factory=list)
    diffs: list[ForecastDiff] = Field(default_factory=list)
    message: str = ""


DISCLAIMER = (
    "Lumen is an educational research tool. It is not investment advice. "
    "All trades are paper trades on an anonymised historical dataset. "
    "Probabilities are uncertain estimates, not promises of returns."
)
