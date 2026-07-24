from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any

@dataclass
class EventCandidate:
    event_code: str
    category_code: str
    title: str
    summary: str
    polarity: int
    base_score: float
    confidence: float
    materiality_score: float
    source_type: str
    form_type: str | None = None
    evidence: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

@dataclass
class EventDecision:
    event_code: str
    signed_score: float
    confidence: float
    materiality_score: float
    severity: str
    explanation: str
