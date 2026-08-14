from __future__ import annotations
import argparse,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.db import get_connection

def pct(v):
    return "N/A" if v is None else f"{v*100:.2f}%"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--run-id",type=int)
    args=p.parse_args()
    with get_connection() as conn:
        if args.run_id:
            run=conn.execute(
                "SELECT * FROM backtest_run WHERE backtest_run_id=?",
                (args.run_id,)
            ).fetchone()
        else:
            run=conn.execute(
                "SELECT * FROM backtest_run ORDER BY backtest_run_id DESC LIMIT 1"
            ).fetchone()
        if not run:
            raise SystemExit("No backtest run found.")
        s=conn.execute(
            "SELECT * FROM backtest_summary WHERE backtest_run_id=?",
            (run["backtest_run_id"],)
        ).fetchone()

    print(f"Backtest #{run['backtest_run_id']} - {run['run_name']}")
    print(f"{run['start_date']} -> {run['end_date']} | {run['status']}")
    print("="*70)
    if not s:
        print("Summary not available.")
        return
    print(f"Signals: {s['signal_count']}")
    print(f"Avg 5d return: {pct(s['avg_return_5d'])}")
    print(f"Avg 20d return: {pct(s['avg_return_20d'])}")
    print(f"Avg 30d max gain: {pct(s['avg_max_gain_30d'])}")
    print(f"Avg max drawdown: {pct(s['avg_max_drawdown_30d'])}")
    print(f"Hit +20%: {pct(s['hit_20pct_rate'])}")
    print(f"Hit +50%: {pct(s['hit_50pct_rate'])}")
    print(f"Hit +100%: {pct(s['hit_100pct_rate'])}")
    print(f"Portfolio return: {pct(s['portfolio_return'])}")
    print(f"Portfolio max drawdown: {pct(s['portfolio_max_drawdown'])}")

if __name__=="__main__":
    main()
