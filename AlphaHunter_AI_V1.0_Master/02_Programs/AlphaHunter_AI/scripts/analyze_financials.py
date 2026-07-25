from __future__ import annotations
import argparse, json, sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.financial_engine.companyfacts import FactPoint
from app.financial_engine.metrics import analyze_metric, derive_financials
from app.financial_engine.scoring import calculate_financial_scores


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", action="append")
    p.add_argument("--all-active", action="store_true")
    p.add_argument("--scan-targets", action="store_true")
    p.add_argument("--as-of", default=date.today().isoformat())
    args = p.parse_args()

    config = json.loads(
        (ROOT / "config/financial/concepts.json").read_text(encoding="utf-8")
    )["metrics"]

    with get_connection() as conn:
        if args.ticker:
            marks = ",".join("?" for _ in args.ticker)
            stocks = conn.execute(
                f"SELECT stock_id,ticker FROM stock_master WHERE ticker IN ({marks})",
                tuple(t.upper() for t in args.ticker),
            ).fetchall()
        elif args.scan_targets:
            stocks = conn.execute(
                """
                SELECT sm.stock_id,sm.ticker
                FROM scan_target st
                JOIN stock_master sm ON sm.stock_id=st.stock_id
                WHERE sm.is_active=1
                """
            ).fetchall()
        elif args.all_active:
            stocks = conn.execute(
                "SELECT stock_id,ticker FROM stock_master WHERE is_active=1"
            ).fetchall()
        else:
            raise SystemExit("Specify --ticker, --scan-targets, or --all-active")

    for stock in stocks:
        analyses = {}
        latest = {}
        growth = {}

        with get_connection() as conn:
            for metric, spec in config.items():
                rows = conn.execute(
                    """SELECT metric_code,concept_code,unit,fact_value,period_start,
                       period_end,filed_date,form_type,fiscal_year,fiscal_period,
                       accession_no,frame
                       FROM financial_fact
                       WHERE stock_id=? AND metric_code=? AND filed_date<=?
                       ORDER BY period_end,filed_date""",
                    (stock["stock_id"], metric, args.as_of)
                ).fetchall()
                points = [
                    FactPoint(
                        metric=r["metric_code"], concept=r["concept_code"],
                        unit=r["unit"], value=r["fact_value"],
                        start=r["period_start"], end=r["period_end"],
                        filed=r["filed_date"], form=r["form_type"],
                        fiscal_year=r["fiscal_year"],
                        fiscal_period=r["fiscal_period"],
                        accession_no=r["accession_no"], frame=r["frame"]
                    ) for r in rows
                ]
                analysis = analyze_metric(points, spec["kind"])
                analyses[metric] = analysis
                latest[metric] = analysis.current_value
                growth[metric] = analysis.yoy_growth

        derived = derive_financials(latest)
        scores = calculate_financial_scores(growth, latest, derived)
        explanation = (
            f"Revenue growth={growth.get('revenue')}; "
            f"gross margin={derived.get('gross_margin')}; "
            f"OCF margin={derived.get('operating_cash_flow_margin')}; "
            f"current ratio={derived.get('current_ratio')}; "
            f"share growth={growth.get('shares_outstanding')}."
        )

        values = {
            **latest, **derived,
            "revenue_growth": growth.get("revenue"),
            "gross_profit_growth": growth.get("gross_profit"),
            "operating_cash_flow_growth": growth.get("operating_cash_flow"),
            "shares_growth": growth.get("shares_outstanding"),
        }

        with get_connection() as conn:
            conn.execute(
                """INSERT INTO financial_analysis(
                    stock_id,analysis_date,as_of_date,revenue,revenue_growth,
                    gross_profit,gross_profit_growth,gross_margin,operating_income,
                    net_income,operating_cash_flow,operating_cash_flow_growth,
                    operating_cash_flow_margin,capex,free_cash_flow,cash,assets,
                    liabilities,current_assets,current_liabilities,current_ratio,
                    liabilities_to_assets,shares_outstanding,shares_growth,
                    growth_score,quality_score,balance_score,fundamental_score,
                    cash_risk,dilution_risk,financial_risk_score,rating,explanation
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(stock_id,analysis_date,as_of_date) DO UPDATE SET
                    fundamental_score=excluded.fundamental_score,
                    financial_risk_score=excluded.financial_risk_score,
                    rating=excluded.rating,explanation=excluded.explanation""",
                (
                    stock["stock_id"], date.today().isoformat(), args.as_of,
                    values.get("revenue"), values.get("revenue_growth"),
                    values.get("gross_profit"), values.get("gross_profit_growth"),
                    values.get("gross_margin"), values.get("operating_income"),
                    values.get("net_income"), values.get("operating_cash_flow"),
                    values.get("operating_cash_flow_growth"),
                    values.get("operating_cash_flow_margin"), values.get("capex"),
                    values.get("free_cash_flow"), values.get("cash"),
                    values.get("assets"), values.get("liabilities"),
                    values.get("current_assets"), values.get("current_liabilities"),
                    values.get("current_ratio"), values.get("liabilities_to_assets"),
                    values.get("shares_outstanding"), values.get("shares_growth"),
                    scores["growth_score"], scores["quality_score"],
                    scores["balance_score"], scores["fundamental_score"],
                    scores["cash_risk"], scores["dilution_risk"],
                    scores["financial_risk_score"], scores["rating"], explanation,
                )
            )
        print(
            f"[OK] {stock['ticker']}: Fundamental={scores['fundamental_score']} "
            f"Risk={scores['financial_risk_score']} {scores['rating']}"
        )


if __name__ == "__main__":
    main()
