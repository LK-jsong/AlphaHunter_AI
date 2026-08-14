from __future__ import annotations
import argparse,csv,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.db import get_connection

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--run-id",type=int,required=True)
    p.add_argument("--output",default="data/backtest_signals.csv")
    args=p.parse_args()
    with get_connection() as conn:
        rows=conn.execute(
            """SELECT bs.signal_date,sm.ticker,bs.signal_strength,
                      bs.alpha_score,bs.risk_score,bs.net_score,
                      bs.similarity_score,bs.feature_coverage,bs.rating,
                      MAX(CASE WHEN bso.horizon_days=5 THEN bso.net_return END) return_5d,
                      MAX(CASE WHEN bso.horizon_days=20 THEN bso.net_return END) return_20d,
                      MAX(CASE WHEN bso.horizon_days=30 THEN bso.net_return END) return_30d,
                      MAX(CASE WHEN bso.horizon_days=30 THEN bso.max_gain END) max_gain_30d,
                      MAX(CASE WHEN bso.horizon_days=30 THEN bso.max_drawdown END) max_drawdown_30d
               FROM backtest_signal bs
               JOIN stock_master sm ON sm.stock_id=bs.stock_id
               LEFT JOIN backtest_signal_outcome bso
                 ON bso.backtest_signal_id=bs.backtest_signal_id
               WHERE bs.backtest_run_id=?
               GROUP BY bs.backtest_signal_id
               ORDER BY bs.signal_date,bs.signal_strength DESC""",
            (args.run_id,)
        ).fetchall()
    path=ROOT/args.output
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0].keys() if rows else [])
        if rows:
            writer.writeheader()
            writer.writerows(dict(r) for r in rows)
    print(path)

if __name__=="__main__":
    main()
