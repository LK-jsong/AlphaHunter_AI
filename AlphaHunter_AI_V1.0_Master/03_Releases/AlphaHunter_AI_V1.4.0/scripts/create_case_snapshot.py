from __future__ import annotations
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.case_engine import build_feature_vector, normalize_vector, future_outcomes


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    p.add_argument("--anchor-date", required=True)
    p.add_argument("--case-name", required=True)
    p.add_argument("--case-type", default="PRE_BREAKOUT")
    p.add_argument("--thesis", default="")
    args=p.parse_args()

    config=json.loads(
        (ROOT/"config/case/features.json").read_text(encoding="utf-8")
    )

    with get_connection() as conn:
        stock=conn.execute(
            "SELECT stock_id,ticker FROM stock_master WHERE ticker=?",
            (args.ticker.upper(),)
        ).fetchone()
        if not stock:
            raise SystemExit("Ticker not found.")

        case=conn.execute(
            "SELECT case_id FROM case_library WHERE ticker=?",
            (args.ticker.upper(),)
        ).fetchone()
        if not case:
            cur=conn.execute(
                """INSERT INTO case_library(
                    ticker,case_name,case_type,case_date,description
                ) VALUES(?,?,?,?,?) RETURNING case_id""",
                (args.ticker.upper(),args.case_name,args.case_type,
                 args.anchor_date,args.thesis)
            )
            case_id=cur.fetchone()[0]
        else:
            case_id=case["case_id"]

        vector=build_feature_vector(
            conn,stock["stock_id"],stock["ticker"],args.anchor_date
        )
        normalized=normalize_vector(vector.values,config)
        cur=conn.execute(
            """INSERT INTO case_snapshot(
                case_id,stock_id,case_name,anchor_date,case_type,thesis,
                feature_json,normalized_feature_json,feature_coverage,vector_version
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(case_id,anchor_date,vector_version) DO UPDATE SET
                feature_json=excluded.feature_json,
                normalized_feature_json=excluded.normalized_feature_json,
                feature_coverage=excluded.feature_coverage,
                thesis=excluded.thesis,updated_at=CURRENT_TIMESTAMP
            RETURNING case_snapshot_id""",
            (
                case_id,stock["stock_id"],args.case_name,args.anchor_date,
                args.case_type,args.thesis,
                json.dumps(vector.values,ensure_ascii=False),
                json.dumps(normalized,ensure_ascii=False),
                vector.coverage,vector.vector_version
            )
        )
        snapshot_id=cur.fetchone()[0]
        outcome=future_outcomes(conn,stock["stock_id"],args.anchor_date)
        if outcome:
            conn.execute(
                """INSERT INTO case_outcome(
                    case_snapshot_id,anchor_close,return_5d,return_10d,
                    return_20d,return_30d,max_gain_30d,max_drawdown_30d,
                    hit_50pct_30d,hit_100pct_30d,available_days
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(case_snapshot_id) DO UPDATE SET
                    anchor_close=excluded.anchor_close,
                    return_5d=excluded.return_5d,
                    return_10d=excluded.return_10d,
                    return_20d=excluded.return_20d,
                    return_30d=excluded.return_30d,
                    max_gain_30d=excluded.max_gain_30d,
                    max_drawdown_30d=excluded.max_drawdown_30d,
                    hit_50pct_30d=excluded.hit_50pct_30d,
                    hit_100pct_30d=excluded.hit_100pct_30d,
                    available_days=excluded.available_days""",
                (
                    snapshot_id,outcome.get("anchor_close"),
                    outcome.get("return_5d"),outcome.get("return_10d"),
                    outcome.get("return_20d"),outcome.get("return_30d"),
                    outcome.get("max_gain_30d"),
                    outcome.get("max_drawdown_30d"),
                    outcome.get("hit_50pct_30d"),
                    outcome.get("hit_100pct_30d"),
                    outcome.get("available_days")
                )
            )
    print(f"[OK] case={args.case_name} ticker={args.ticker.upper()} "
          f"anchor={args.anchor_date} coverage={vector.coverage:.0%}")


if __name__=="__main__":
    main()
