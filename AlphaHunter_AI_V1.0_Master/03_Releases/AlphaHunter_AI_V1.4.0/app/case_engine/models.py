from __future__ import annotations
from dataclasses import dataclass
from typing import Any

@dataclass
class FeatureVector:
    stock_id: int
    ticker: str
    as_of_date: str
    values: dict[str, float | None]
    coverage: float
    vector_version: str = "case-vector-v1"

@dataclass
class SimilarityResult:
    case_id: int
    case_name: str
    ticker: str
    anchor_date: str
    total_similarity: float
    market_similarity: float
    event_similarity: float
    financial_similarity: float
    overlap_ratio: float
    explanation: str
