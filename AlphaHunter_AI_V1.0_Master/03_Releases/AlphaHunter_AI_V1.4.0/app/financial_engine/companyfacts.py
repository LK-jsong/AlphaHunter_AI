from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass
class FactPoint:
    metric: str
    concept: str
    unit: str
    value: float
    start: str | None
    end: str
    filed: str
    form: str
    fiscal_year: int | None
    fiscal_period: str | None
    accession_no: str | None
    frame: str | None


def extract_metric_points(
    companyfacts: dict[str, Any],
    metric: str,
    aliases: list[str],
    units: list[str],
    allowed_forms: set[str] | None = None,
) -> list[FactPoint]:
    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    for concept in aliases:
        node = us_gaap.get(concept)
        if not node:
            continue
        points: list[FactPoint] = []
        unit_map = node.get("units", {})
        for unit in units:
            for raw in unit_map.get(unit, []):
                form = raw.get("form")
                if allowed_forms and form not in allowed_forms:
                    continue
                if raw.get("val") is None or not raw.get("end") or not raw.get("filed"):
                    continue
                points.append(FactPoint(
                    metric=metric,
                    concept=concept,
                    unit=unit,
                    value=float(raw["val"]),
                    start=raw.get("start"),
                    end=raw["end"],
                    filed=raw["filed"],
                    form=form,
                    fiscal_year=raw.get("fy"),
                    fiscal_period=raw.get("fp"),
                    accession_no=raw.get("accn"),
                    frame=raw.get("frame"),
                ))
        if points:
            return deduplicate_points(points)
    return []


def deduplicate_points(points: list[FactPoint]) -> list[FactPoint]:
    # Same period may be restated in a later filing. Keep the latest filed value,
    # but available-time logic allows historic backtests to choose earlier facts.
    keyed: dict[tuple, FactPoint] = {}
    for point in sorted(points, key=lambda p: p.filed):
        key = (point.metric, point.start, point.end, point.form, point.fiscal_period)
        keyed[key] = point
    return sorted(keyed.values(), key=lambda p: (p.end, p.filed))


def available_as_of(points: list[FactPoint], as_of: str) -> list[FactPoint]:
    return [p for p in points if p.filed <= as_of]


def latest_points_by_period(
    points: list[FactPoint],
    as_of: str | None = None,
) -> list[FactPoint]:
    filtered = available_as_of(points, as_of) if as_of else points
    keyed: dict[tuple, FactPoint] = {}
    for point in sorted(filtered, key=lambda p: p.filed):
        key = (point.start, point.end, point.fiscal_period)
        keyed[key] = point
    return sorted(keyed.values(), key=lambda p: p.end)
