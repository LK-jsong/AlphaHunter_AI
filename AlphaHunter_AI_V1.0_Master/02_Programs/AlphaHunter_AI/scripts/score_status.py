from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.score_engine import MODEL_VERSION


def main() -> None:
    parser = argparse.ArgumentParser(description="Report unified score coverage.")
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args()
    with get_connection() as conn:
        summary = conn.execute(
            """SELECT COUNT(*) scored,AVG(alpha_score) avg_alpha,
                      AVG(risk_score) avg_risk,AVG(net_score) avg_net
               FROM score_daily WHERE score_date=? AND model_version=?""",
            (args.as_of, MODEL_VERSION),
        ).fetchone()
        ratings = {
            row["rating"]: row["amount"] for row in conn.execute(
                """SELECT rating,COUNT(*) amount FROM score_daily
                   WHERE score_date=? AND model_version=? GROUP BY rating""",
                (args.as_of, MODEL_VERSION),
            )
        }
        coverage = conn.execute(
            """SELECT AVG(raw_value) average,MIN(raw_value) minimum,
                      MAX(raw_value) maximum
               FROM score_component WHERE score_date=? AND model_version=?
                 AND component_name='DATA_COVERAGE'""",
            (args.as_of, MODEL_VERSION),
        ).fetchone()
        available = {
            row["component_name"]: row["amount"] for row in conn.execute(
                """SELECT component_name,COUNT(*) amount FROM score_component
                   WHERE score_date=? AND model_version=? AND raw_value IS NOT NULL
                     AND component_name<>'DATA_COVERAGE'
                   GROUP BY component_name ORDER BY component_name""",
                (args.as_of, MODEL_VERSION),
            )
        }
    print(json.dumps({
        "as_of": args.as_of,
        "model_version": MODEL_VERSION,
        "scored": summary["scored"],
        "averages": {
            "alpha": round(summary["avg_alpha"] or 0, 2),
            "risk": round(summary["avg_risk"] or 0, 2),
            "net": round(summary["avg_net"] or 0, 2),
        },
        "alpha_coverage": {
            "average": round(coverage["average"] or 0, 2),
            "minimum": round(coverage["minimum"] or 0, 2),
            "maximum": round(coverage["maximum"] or 0, 2),
        },
        "available_component_counts": available,
        "ratings": ratings,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
