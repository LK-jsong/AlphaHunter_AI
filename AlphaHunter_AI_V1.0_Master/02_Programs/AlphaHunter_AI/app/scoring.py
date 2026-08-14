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

RISK_WEIGHTS = {
    "dilution_risk": 0.35,
    "delisting_risk": 0.25,
    "liquidity_risk": 0.20,
    "cash_risk": 0.20,
}


def clamp(value: float, minimum: float = 0, maximum: float = 100) -> float:
    return max(minimum, min(maximum, value))


def calculate_alpha(features: FeatureSet) -> float:
    return round(clamp(sum(
        getattr(features, name) * weight
        for name, weight in WEIGHTS.items()
    )), 2)


def calculate_net_rating(alpha: float, risk: float) -> tuple[float, str]:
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
    return round(net, 2), rating


def calculate_scores(features: FeatureSet) -> tuple[float, float, float, str]:
    alpha = calculate_alpha(features)
    risk = (
        features.dilution_risk * 0.35
        + features.delisting_risk * 0.25
        + features.liquidity_risk * 0.20
        + features.cash_risk * 0.20
    )
    risk = round(clamp(risk), 2)
    net, rating = calculate_net_rating(alpha, risk)
    return alpha, risk, net, rating


def calculate_available_scores(
    features: FeatureSet,
    available_features: set[str],
    available_risks: set[str],
) -> tuple[float, float, float, str, float, float]:
    """Score only observed inputs and report weighted data coverage.

    Missing optional feeds are excluded from the denominator instead of being
    silently treated as zero. This keeps an unavailable feed from becoming a
    negative opinion about the company.
    """
    alpha_weight = sum(WEIGHTS[name] for name in available_features)
    risk_weight = sum(RISK_WEIGHTS[name] for name in available_risks)
    alpha = (
        sum(getattr(features, name) * WEIGHTS[name] for name in available_features)
        / alpha_weight
        if alpha_weight else 0.0
    )
    risk = (
        sum(getattr(features, name) * RISK_WEIGHTS[name] for name in available_risks)
        / risk_weight
        if risk_weight else 0.0
    )
    alpha = round(clamp(alpha), 2)
    risk = round(clamp(risk), 2)
    alpha_coverage = alpha_weight / sum(WEIGHTS.values()) * 100
    risk_coverage = risk_weight / sum(RISK_WEIGHTS.values()) * 100
    observed_net, rating = calculate_net_rating(alpha, risk)
    confidence = (alpha_coverage * 0.7 + risk_coverage * 0.3) / 100
    net = round(clamp(observed_net * (0.65 + 0.35 * confidence)), 2)
    rating = (
        "HIGH_RISK" if risk >= 75 else
        "FOCUS" if net >= 80 else
        "TRIAL" if net >= 65 else
        "WATCH" if net >= 45 else "IGNORE"
    )
    if alpha_coverage < 40 and rating not in {"IGNORE", "HIGH_RISK"}:
        rating = "WATCH"
    elif alpha_coverage < 60 and rating == "FOCUS":
        rating = "TRIAL"
    return (
        alpha, risk, net, rating,
        round(alpha_coverage, 2),
        round(risk_coverage, 2),
    )
