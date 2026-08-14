from __future__ import annotations
from datetime import date
from app.financial_engine.companyfacts import FactPoint


def days_between(start: str | None, end: str) -> int | None:
    if not start:
        return None
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def classify_duration(point: FactPoint) -> str:
    days = days_between(point.start, point.end)
    if days is None:
        return "instant"
    if 70 <= days <= 110:
        return "quarter"
    if 160 <= days <= 205:
        return "half_year_ytd"
    if 245 <= days <= 300:
        return "nine_month_ytd"
    if 330 <= days <= 380:
        return "annual"
    return "other"


def comparable_series(points: list[FactPoint], kind: str) -> list[FactPoint]:
    if kind == "instant":
        return sorted(points, key=lambda p: p.end)
    return sorted(
        [p for p in points if classify_duration(p) in {"quarter", "annual"}],
        key=lambda p: p.end,
    )
