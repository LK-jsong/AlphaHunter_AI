from __future__ import annotations
from app.event_engine.models import EventCandidate, EventDecision

def score_event(candidate: EventCandidate, repetition_30d: int = 0, source_reliability: float = 1.0) -> EventDecision:
    continuity = min(18.0, repetition_30d * 4.5)
    raw = (
        candidate.base_score * 0.50
        + candidate.materiality_score * 0.25
        + candidate.confidence * 100 * 0.20
        + continuity * 0.05
    )
    signed = candidate.polarity * raw * max(0.5, min(1.0, source_reliability))
    magnitude = abs(signed)
    severity = "CRITICAL" if magnitude >= 80 else "HIGH" if magnitude >= 65 else "MEDIUM" if magnitude >= 45 else "LOW"
    direction = "positive" if signed > 0 else "negative" if signed < 0 else "neutral"
    explanation = (
        f"{candidate.title}: {direction}; confidence {candidate.confidence:.0%}; "
        f"materiality {candidate.materiality_score:.0f}; 30d repetitions {repetition_30d}."
    )
    return EventDecision(
        event_code=candidate.event_code,
        signed_score=round(signed, 2),
        confidence=candidate.confidence,
        materiality_score=candidate.materiality_score,
        severity=severity,
        explanation=explanation,
    )
