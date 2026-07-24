from __future__ import annotations

def clamp(v: float) -> float:
    return max(0.0, min(100.0, v))

def build_signal_strength(
    alpha_score: float,
    risk_score: float,
    net_score: float,
    similarity_score: float,
    feature_coverage: float,
) -> float:
    coverage_component = feature_coverage * 100.0
    score = (
        alpha_score * 0.25
        + net_score * 0.25
        + similarity_score * 0.30
        + coverage_component * 0.10
        + (100.0 - risk_score) * 0.10
    )
    return round(clamp(score), 2)

def signal_rating(strength: float, risk_score: float) -> str:
    if risk_score >= 80:
        return "REJECT"
    if strength >= 50:
        return "FOCUS"
    if strength >= 40:
        return "TRIAL"
    if strength >= 25:
        return "WATCH"
    return "IGNORE"
