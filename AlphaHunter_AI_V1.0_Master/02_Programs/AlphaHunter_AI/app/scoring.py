from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FeatureSet:
    news_score: float = 0
    event_continuity_score: float = 0
    volume_score: float = 0
    float_score: float = 0
    insider_score: float = 0
    technical_score: float = 0
    fundamental_score: float = 0
    social_score: float = 0
    option_score: float = 0
    dilution_risk: float = 0
    delisting_risk: float = 0
    liquidity_risk: float = 0
    cash_risk: float = 0


WEIGHTS = {
    "news_score": 0.15,
    "event_continuity_score": 0.10,
    "volume_score": 0.20,
    "float_score": 0.10,
    "insider_score": 0.08,
    "technical_score": 0.15,
    "fundamental_score": 0.12,
    "social_score": 0.05,
    "option_score": 0.05,
}


def clamp(value: float, minimum: float = 0, maximum: float = 100) -> float:
    return max(minimum, min(maximum, value))


def calculate_scores(features: FeatureSet) -> tuple[float, float, float, str]:
    alpha = sum(
        getattr(features, name) * weight
        for name, weight in WEIGHTS.items()
    )
    risk = (
        features.dilution_risk * 0.35
        + features.delisting_risk * 0.25
        + features.liquidity_risk * 0.20
        + features.cash_risk * 0.20
    )
    alpha = clamp(alpha)
    risk = clamp(risk)
    net = clamp(alpha - risk * 0.45)

    if risk >= 75:
        rating = "HIGH_RISK"
    elif net >= 80:
        rating = "FOCUS"
    elif net >= 65:
        rating = "TRIAL"
    elif net >= 45:
        rating = "WATCH"
    else:
        rating = "IGNORE"

    return round(alpha, 2), round(risk, 2), round(net, 2), rating
