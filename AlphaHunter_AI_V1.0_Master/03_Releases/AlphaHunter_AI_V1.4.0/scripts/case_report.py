from __future__ import annotations
import argparse,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.db import get_connection

def pct(v):
    return "N/A" if v is None else f"{v*100:.1f}%"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ticker")
    args=p.parse_args()
    with get_connection() as conn:
        sql="""SELECT sm.ticker,cs.case_name,cs.anchor_date,cs.case_type,
                      cs.feature_coverage,co.return_5d,co.return_20d,
                      co.max_gain_30d,co.max_drawdown_30d,
                      co.hit_50pct_30d,co.hit_100pct_30d
               FROM case_snapshot cs
               JOIN stock_master sm ON sm.stock_id=cs.stock_id
               LEFT JOIN case_outcome co
                 ON co.case_snapshot_id=cs.case_snapshot_id"""
        params=()
        if args.ticker:
            sql+=" WHERE sm.ticker=?"
            params=(args.ticker.upper(),)
        sql+=" ORDER BY cs.anchor_date DESC"
        rows=conn.execute(sql,params).fetchall()

    for r in rows:
        print(f"{r['ticker']} | {r['case_name']} | {r['anchor_date']} | "
              f"coverage={r['feature_coverage']:.0%}")
        print(f"  5d={pct(r['return_5d'])} 20d={pct(r['return_20d'])} "
              f"max30={pct(r['max_gain_30d'])} "
              f"drawdown={pct(r['max_drawdown_30d'])} "
              f"hit50={r['hit_50pct_30d']} hit100={r['hit_100pct_30d']}")

if __name__=="__main__":
    main()
