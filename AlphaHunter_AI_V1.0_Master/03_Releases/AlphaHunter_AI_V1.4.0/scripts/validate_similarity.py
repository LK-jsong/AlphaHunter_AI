from __future__ import annotations
import sys
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.db import get_connection

BUCKETS=[
    ("90-100",90,101),
    ("80-90",80,90),
    ("70-80",70,80),
    ("60-70",60,70),
    ("0-60",0,60),
]

def main():
    today=date.today().isoformat()
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM case_validation_summary WHERE validation_date=?",
            (today,)
        )
        for name,low,high in BUCKETS:
            r=conn.execute(
                """SELECT COUNT(*) AS n,
                          AVG(co.return_5d) AS avg5,
                          AVG(co.return_20d) AS avg20,
                          AVG(co.max_gain_30d) AS avggain,
                          AVG(co.hit_50pct_30d) AS hit50,
                          AVG(co.hit_100pct_30d) AS hit100,
                          AVG(co.max_drawdown_30d) AS avgdd
                   FROM similarity_match sm
                   JOIN case_snapshot cs
                     ON cs.case_snapshot_id=sm.case_snapshot_id
                   JOIN case_outcome co
                     ON co.case_snapshot_id=cs.case_snapshot_id
                   WHERE sm.total_similarity>=?
                     AND sm.total_similarity<?""",
                (low,high)
            ).fetchone()
            conn.execute(
                """INSERT INTO case_validation_summary(
                    validation_date,similarity_bucket,sample_count,
                    avg_return_5d,avg_return_20d,avg_max_gain_30d,
                    hit_50pct_rate,hit_100pct_rate,avg_max_drawdown_30d
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    today,name,r["n"],r["avg5"],r["avg20"],
                    r["avggain"],r["hit50"],r["hit100"],r["avgdd"]
                )
            )
            print(
                f"{name}: n={r['n']} avg20={r['avg20']} "
                f"hit50={r['hit50']} hit100={r['hit100']}"
            )

if __name__=="__main__":
    main()
