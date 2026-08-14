from __future__ import annotations
import math

def cosine_similarity(a: dict[str, float], b: dict[str, float]) -> float:
    keys = sorted(set(a) | set(b))
    dot = sum(a.get(k, 0.0) * b.get(k, 0.0) for k in keys)
    na = math.sqrt(sum(a.get(k, 0.0) ** 2 for k in keys))
    nb = math.sqrt(sum(b.get(k, 0.0) ** 2 for k in keys))
    return 0.0 if na == 0 or nb == 0 else dot / (na * nb)

def rank_similar(current: dict[str, float], cases: list[dict], top_n: int = 5) -> list[dict]:
    ranked = []
    for case in cases:
        score = cosine_similarity(current, case["features"])
        ranked.append({**case, "similarity": round(score * 100, 2)})
    return sorted(ranked, key=lambda x: x["similarity"], reverse=True)[:top_n]
