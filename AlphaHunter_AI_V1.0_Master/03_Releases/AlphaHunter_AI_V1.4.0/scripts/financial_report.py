from __future__ import annotations
import argparse, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection


def pct(value):
    return "N/A" if value is None else f"{value*100:.1f}%"

def money(value):
    return "N/A" if value is None else f"${value:,.0f}"


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    a=p.parse_args()
    with get_connection() as conn:
        r=conn.execute(
            """SELECT fa.* FROM financial_analysis fa
               JOIN stock_master sm ON sm.stock_id=fa.stock_id
               WHERE sm.ticker=? ORDER BY fa.as_of_date DESC LIMIT 1""",
            (a.ticker.upper(),)
        ).fetchone()
    if not r:
        raise SystemExit("No financial analysis found.")
    print(f"{a.ticker.upper()} Financial Intelligence — {r['as_of_date']}")
    print("="*65)
    print(f"Revenue: {money(r['revenue'])} | growth: {pct(r['revenue_growth'])}")
    print(f"Gross margin: {pct(r['gross_margin'])}")
    print(f"Operating cash flow: {money(r['operating_cash_flow'])}")
    print(f"Cash: {money(r['cash'])} | Current ratio: {r['current_ratio']}")
    print(f"Shares growth: {pct(r['shares_growth'])}")
    print(f"Fundamental: {r['fundamental_score']:.1f}")
    print(f"Financial risk: {r['financial_risk_score']:.1f}")
    print(f"Rating: {r['rating']}")
    print(r["explanation"])


if __name__ == "__main__":
    main()
