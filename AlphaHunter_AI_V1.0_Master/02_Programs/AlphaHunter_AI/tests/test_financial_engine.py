from app.financial_engine.companyfacts import extract_metric_points
from app.financial_engine.metrics import analyze_metric, derive_financials
from app.financial_engine.scoring import calculate_financial_scores


def test_extract_revenue_alias():
    raw={"facts":{"us-gaap":{"Revenues":{"units":{"USD":[
        {"val":100,"start":"2025-01-01","end":"2025-12-31","filed":"2026-02-01","form":"10-K","fy":2025,"fp":"FY","accn":"x"},
        {"val":130,"start":"2026-01-01","end":"2026-12-31","filed":"2027-02-01","form":"10-K","fy":2026,"fp":"FY","accn":"y"}
    ]}}}}}
    pts=extract_metric_points(raw,"revenue",["Revenues"],["USD"],{"10-K"})
    result=analyze_metric(pts,"duration")
    assert round(result.yoy_growth,2)==0.30


def test_derived_ratios():
    d=derive_financials({
        "revenue":100,"gross_profit":40,"operating_cash_flow":10,
        "capex":3,"cash":20,"current_assets":50,"current_liabilities":25,
        "liabilities":40,"assets":100
    })
    assert d["gross_margin"]==0.4
    assert d["free_cash_flow"]==7
    assert d["current_ratio"]==2


def test_dilution_increases_risk():
    low=calculate_financial_scores(
        {"shares_outstanding":0.01},{},{"current_ratio":1.5}
    )
    high=calculate_financial_scores(
        {"shares_outstanding":0.50},{},{"current_ratio":1.5}
    )
    assert high["dilution_risk"] > low["dilution_risk"]
