from __future__ import annotations
import argparse
from datetime import date
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan-targets", action="store_true")
    args = parser.parse_args()
    today = date.today().isoformat()
    with get_connection() as conn:
        target_join = "JOIN scan_target st ON st.stock_id=fa.stock_id" if args.scan_targets else ""
        rows = conn.execute(
            f"""SELECT fa.stock_id,fa.fundamental_score,fa.cash_risk,
                      fa.dilution_risk,fa.financial_risk_score
               FROM financial_analysis fa
               {target_join}
               JOIN (
                 SELECT stock_id,MAX(as_of_date) AS max_as_of
                 FROM financial_analysis GROUP BY stock_id
               ) x ON x.stock_id=fa.stock_id AND x.max_as_of=fa.as_of_date"""
        ).fetchall()

        for row in rows:
            current = conn.execute(
                """SELECT * FROM score_daily WHERE stock_id=? AND score_date=?""",
                (row["stock_id"], today)
            ).fetchone()
            if current:
                alpha = float(current["alpha_score"])
                old_fundamental = float(current["fundamental_score"])
                # scoring.py fundamental weight is 12%.
                alpha = max(0, min(100, alpha - old_fundamental*0.12
                                   + row["fundamental_score"]*0.12))
                risk = max(
                    float(current["risk_score"]),
                    row["financial_risk_score"]
                )
                net = max(0, min(100, alpha - risk*0.45))
                rating = (
                    "HIGH_RISK" if risk >= 75 else
                    "FOCUS" if net >= 80 else
                    "TRIAL" if net >= 65 else
                    "WATCH" if net >= 45 else "IGNORE"
                )
                conn.execute(
                    """UPDATE score_daily SET fundamental_score=?,alpha_score=?,
                       risk_score=?,net_score=?,rating=?,
                       explanation=COALESCE(explanation,'') || ?
                       WHERE stock_id=? AND score_date=?""",
                    (
                        row["fundamental_score"], round(alpha,2), round(risk,2),
                        round(net,2), rating,
                        f" Financial fundamental={row['fundamental_score']:.1f}; "
                        f"cash risk={row['cash_risk']:.1f}; "
                        f"dilution risk={row['dilution_risk']:.1f}.",
                        row["stock_id"], today
                    )
                )
            else:
                risk = row["financial_risk_score"]
                alpha = row["fundamental_score"] * 0.12
                net = max(0, alpha - risk*0.45)
                conn.execute(
                    """INSERT INTO score_daily(
                       stock_id,score_date,fundamental_score,alpha_score,risk_score,
                       net_score,rating,explanation,model_version
                    ) VALUES(?,?,?,?,?,?,? ,?,'financial-rule-v1')""",
                    (
                        row["stock_id"], today, row["fundamental_score"],
                        round(alpha,2), round(risk,2), round(net,2),
                        "HIGH_RISK" if risk>=75 else "IGNORE",
                        "Financial-only score; market and event data missing."
                    )
                )
    print(f"Applied financial scores for {len(rows)} stock(s).")


if __name__ == "__main__":
    main()
