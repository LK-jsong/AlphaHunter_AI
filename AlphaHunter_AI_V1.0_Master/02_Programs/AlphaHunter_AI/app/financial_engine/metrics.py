from __future__ import annotations
from dataclasses import dataclass
from app.financial_engine.companyfacts import FactPoint
from app.financial_engine.periods import comparable_series


@dataclass
class MetricAnalysis:
    current_value: float | None
    previous_value: float | None
    yoy_growth: float | None
    trend_score: float
    data_quality: str


def safe_growth(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return (current - previous) / abs(previous)


def analyze_metric(points: list[FactPoint], kind: str) -> MetricAnalysis:
    series = comparable_series(points, kind)
    if not series:
        return MetricAnalysis(None, None, None, 0.0, "MISSING")
    current = series[-1]
    comparable = None

    # Prefer same fiscal period in previous fiscal year.
    if current.fiscal_year is not None:
        candidates = [
            p for p in series[:-1]
            if p.fiscal_year == current.fiscal_year - 1
            and p.fiscal_period == current.fiscal_period
        ]
        if candidates:
            comparable = candidates[-1]

    if comparable is None and len(series) >= 2:
        comparable = series[-2]

    growth = (
        safe_growth(current.value, comparable.value)
        if comparable is not None else None
    )
    trend_score = 50.0
    if growth is not None:
        trend_score = max(0.0, min(100.0, 50.0 + growth * 100.0))
    return MetricAnalysis(
        current_value=current.value,
        previous_value=comparable.value if comparable else None,
        yoy_growth=growth,
        trend_score=round(trend_score, 2),
        data_quality="GOOD" if comparable else "LIMITED",
    )


def ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator


def derive_financials(latest: dict[str, float | None]) -> dict[str, float | None]:
    revenue = latest.get("revenue")
    gross_profit = latest.get("gross_profit")
    operating_cash_flow = latest.get("operating_cash_flow")
    capex = latest.get("capex")
    cash = latest.get("cash")
    current_assets = latest.get("current_assets")
    current_liabilities = latest.get("current_liabilities")
    liabilities = latest.get("liabilities")
    assets = latest.get("assets")

    free_cash_flow = (
        operating_cash_flow - capex
        if operating_cash_flow is not None and capex is not None else None
    )
    return {
        "gross_margin": ratio(gross_profit, revenue),
        "operating_cash_flow_margin": ratio(operating_cash_flow, revenue),
        "free_cash_flow": free_cash_flow,
        "current_ratio": ratio(current_assets, current_liabilities),
        "liabilities_to_assets": ratio(liabilities, assets),
    }
