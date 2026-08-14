from __future__ import annotations
import argparse, json, sys
from datetime import date
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from app.db import get_connection
from app.case_engine import build_feature_vector, normalize_vector, compare_case


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ticker",required=True)
    p.add_argument("--as-of",default=date.today().isoformat())
    p.add_argument("--top",type=int,default=5)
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

        vector=build_feature_vector(
            conn,stock["stock_id"],stock["ticker"],args.as_of
        )
        normalized=normalize_vector(vector.values,config)

        cur=conn.execute(
            """INSERT INTO similarity_run(
                stock_id,as_of_date,vector_version,feature_json,
                normalized_feature_json,feature_coverage
            ) VALUES(?,?,?,?,?,?)
            ON CONFLICT(stock_id,as_of_date,vector_version) DO UPDATE SET
                feature_json=excluded.feature_json,
                normalized_feature_json=excluded.normalized_feature_json,
                feature_coverage=excluded.feature_coverage
            RETURNING similarity_run_id""",
            (
                stock["stock_id"],args.as_of,vector.vector_version,
                json.dumps(vector.values,ensure_ascii=False),
                json.dumps(normalized,ensure_ascii=False),vector.coverage
            )
        )
        run_id=cur.fetchone()[0]

        cases=conn.execute(
            """SELECT cs.case_snapshot_id,cs.case_id,cs.case_name,
                      cs.anchor_date,cs.normalized_feature_json,sm.ticker
               FROM case_snapshot cs
               JOIN stock_master sm ON sm.stock_id=cs.stock_id
               WHERE NOT (cs.stock_id=? AND cs.anchor_date=?)""",
            (stock["stock_id"],args.as_of)
        ).fetchall()

        results=[]
        for row in cases:
            case_vector=json.loads(row["normalized_feature_json"])
            result=compare_case(
                normalized,case_vector,config,
                {
                    "case_id":row["case_id"],
                    "case_name":row["case_name"],
                    "ticker":row["ticker"],
                    "anchor_date":row["anchor_date"]
                }
            )
            results.append((row["case_snapshot_id"],result))

        results=sorted(
            results,key=lambda x:x[1].total_similarity,reverse=True
        )[:args.top]

        conn.execute(
            "DELETE FROM similarity_match WHERE similarity_run_id=?",
            (run_id,)
        )
        for rank,(snapshot_id,r) in enumerate(results,1):
            conn.execute(
                """INSERT INTO similarity_match(
                    similarity_run_id,rank_no,case_snapshot_id,total_similarity,
                    market_similarity,event_similarity,financial_similarity,
                    overlap_ratio,explanation
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,rank,snapshot_id,r.total_similarity,
                    r.market_similarity,r.event_similarity,
                    r.financial_similarity,r.overlap_ratio,r.explanation
                )
            )

    print(f"{args.ticker.upper()} Similarity as of {args.as_of}")
    print("="*78)
    for rank,(_,r) in enumerate(results,1):
        print(
            f"{rank:>2}. {r.ticker:<7} {r.case_name:<24} "
            f"Total={r.total_similarity:>6.2f}% "
            f"M={r.market_similarity:>5.1f} "
            f"E={r.event_similarity:>5.1f} "
            f"F={r.financial_similarity:>5.1f} "
            f"Overlap={r.overlap_ratio:.0%}"
        )
        print(f"    {r.explanation}")


if __name__=="__main__":
    main()
