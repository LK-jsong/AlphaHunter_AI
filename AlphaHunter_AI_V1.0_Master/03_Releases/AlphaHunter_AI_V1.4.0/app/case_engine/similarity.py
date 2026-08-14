from __future__ import annotations

import math
from collections import defaultdict
from app.case_engine.models import SimilarityResult


def weighted_cosine(
    a: dict[str, float | None],
    b: dict[str, float | None],
    features: list[dict],
    group: str | None = None,
) -> tuple[float, float]:
    specs = [x for x in features if group is None or x["group"] == group]
    dot = na = nb = 0.0
    overlap_weight = total_weight = 0.0

    for spec in specs:
        code = spec["code"]
        weight = float(spec["weight"])
        total_weight += weight
        av = a.get(code)
        bv = b.get(code)
        if av is None or bv is None:
            continue
        overlap_weight += weight
        dot += weight * av * bv
        na += weight * av * av
        nb += weight * bv * bv

    overlap = 0.0 if total_weight == 0 else overlap_weight / total_weight
    if na == 0 or nb == 0:
        return 0.0, overlap
    cosine = dot / math.sqrt(na * nb)
    return max(-1.0, min(1.0, cosine)), overlap


def similarity_percent(cosine: float) -> float:
    # Convert -1..1 to 0..100 while keeping 0 cosine at 50.
    return (cosine + 1.0) * 50.0


def compare_case(
    current: dict[str, float | None],
    case: dict[str, float | None],
    config: dict,
    metadata: dict,
) -> SimilarityResult:
    group_scores = {}
    group_overlaps = {}
    for group in ("market", "event", "financial"):
        cos, overlap = weighted_cosine(
            current, case, config["features"], group=group
        )
        group_scores[group] = similarity_percent(cos)
        group_overlaps[group] = overlap

    group_weights = config["group_weights"]
    usable_weight = sum(
        group_weights[g] * group_overlaps[g]
        for g in group_scores
    )
    if usable_weight == 0:
        total = 0.0
    else:
        total = sum(
            group_scores[g] * group_weights[g] * group_overlaps[g]
            for g in group_scores
        ) / usable_weight

    overall_overlap = sum(
        group_overlaps[g] * group_weights[g] for g in group_scores
    )
    # Coverage penalty prevents sparse cases from appearing falsely precise.
    adjusted = total * (0.65 + 0.35 * overall_overlap)

    strongest = sorted(
        group_scores.items(), key=lambda x: x[1], reverse=True
    )[0]
    explanation = (
        f"Strongest match: {strongest[0]} {strongest[1]:.1f}%; "
        f"feature overlap {overall_overlap:.0%}."
    )

    return SimilarityResult(
        case_id=metadata["case_id"],
        case_name=metadata["case_name"],
        ticker=metadata["ticker"],
        anchor_date=metadata["anchor_date"],
        total_similarity=round(adjusted, 2),
        market_similarity=round(group_scores["market"], 2),
        event_similarity=round(group_scores["event"], 2),
        financial_similarity=round(group_scores["financial"], 2),
        overlap_ratio=round(overall_overlap, 4),
        explanation=explanation,
    )
