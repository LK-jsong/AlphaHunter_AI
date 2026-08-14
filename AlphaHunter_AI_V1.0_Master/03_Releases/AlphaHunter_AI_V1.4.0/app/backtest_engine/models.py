from __future__ import annotations
from dataclasses import dataclass

@dataclass
class SignalCandidate:
    stock_id: int
    ticker: str
    signal_date: str
    alpha_score: float
    risk_score: float
    net_score: float
    similarity_score: float
    feature_coverage: float
    dollar_volume: float
    signal_strength: float
    rating: str
    reason: str

@dataclass
class ForwardOutcome:
    horizon_days: int
    entry_date: str
    entry_price: float
    exit_date: str | None
    exit_price: float | None
    gross_return: float | None
    net_return: float | None
    max_gain: float | None
    max_drawdown: float | None
    hit_20pct: int
    hit_50pct: int
    hit_100pct: int
