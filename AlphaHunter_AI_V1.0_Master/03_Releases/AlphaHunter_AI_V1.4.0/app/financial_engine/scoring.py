from __future__ import annotations


def clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def calculate_financial_scores(
    growth: dict[str, float | None],
    latest: dict[str, float | None],
    derived: dict[str, float | None],
) -> dict[str, float | str]:
    revenue_growth = growth.get("revenue")
    gross_profit_growth = growth.get("gross_profit")
    ocf_growth = growth.get("operating_cash_flow")
    share_growth = growth.get("shares_outstanding")

    growth_score = 50.0
    if revenue_growth is not None:
        growth_score += max(-35, min(35, revenue_growth * 90))
    if gross_profit_growth is not None:
        growth_score += max(-15, min(15, gross_profit_growth * 35))

    quality_score = 50.0
    gross_margin = derived.get("gross_margin")
    ocf_margin = derived.get("operating_cash_flow_margin")
    if gross_margin is not None:
        quality_score += max(-20, min(25, gross_margin * 50))
    if ocf_margin is not None:
        quality_score += max(-30, min(30, ocf_margin * 80))
    if ocf_growth is not None:
        quality_score += max(-15, min(15, ocf_growth * 25))

    balance_score = 50.0
    current_ratio = derived.get("current_ratio")
    leverage = derived.get("liabilities_to_assets")
    if current_ratio is not None:
        balance_score += max(-25, min(25, (current_ratio - 1) * 20))
    if leverage is not None:
        balance_score += max(-30, min(20, (0.65 - leverage) * 60))

    dilution_risk = 20.0
    if share_growth is not None:
        dilution_risk = clamp(20 + share_growth * 180)

    cash_risk = 50.0
    cash = latest.get("cash")
    operating_cash_flow = latest.get("operating_cash_flow")
    if cash is not None and operating_cash_flow is not None:
        if operating_cash_flow >= 0:
            cash_risk = 10.0
        else:
            annual_burn = abs(operating_cash_flow)
            runway_years = cash / annual_burn if annual_burn else 99
            cash_risk = clamp(90 - runway_years * 35)

    fundamental_score = clamp(
        clamp(growth_score) * 0.35
        + clamp(quality_score) * 0.35
        + clamp(balance_score) * 0.30
    )
    risk_score = clamp(cash_risk * 0.65 + dilution_risk * 0.35)

    rating = (
        "STRONG" if fundamental_score >= 75 and risk_score < 45
        else "IMPROVING" if fundamental_score >= 60 and risk_score < 65
        else "MIXED" if fundamental_score >= 40
        else "WEAK"
    )

    return {
        "growth_score": round(clamp(growth_score), 2),
        "quality_score": round(clamp(quality_score), 2),
        "balance_score": round(clamp(balance_score), 2),
        "fundamental_score": round(fundamental_score, 2),
        "cash_risk": round(cash_risk, 2),
        "dilution_risk": round(dilution_risk, 2),
        "financial_risk_score": round(risk_score, 2),
        "rating": rating,
    }
