from __future__ import annotations
import argparse, json, sys, traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from app.db import get_connection
from app.backtest_engine.calendar import trading_dates
from app.backtest_engine import generate_candidates, forward_outcome, simulate_portfolio
from app.backtest_engine.metrics import summarize_signals


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--start",required=True)
    p.add_argument("--end",required=True)
    p.add_argument("--name",default="AlphaHunter Backtest")
    args=p.parse_args()

    feature_config=json.loads(
        (ROOT/"config/case/features.json").read_text(encoding="utf-8")
    )
    backtest_config=json.loads(
        (ROOT/"config/backtest/backtest.json").read_text(encoding="utf-8")
    )

    with get_connection() as conn:
        cur=conn.execute(
            """INSERT INTO backtest_run(
                run_name,start_date,end_date,config_json,status
            ) VALUES(?,?,?,?, 'RUNNING') RETURNING backtest_run_id""",
            (args.name,args.start,args.end,json.dumps(backtest_config))
        )
        run_id=cur.fetchone()[0]

    try:
        with get_connection() as conn:
            dates=trading_dates(conn,args.start,args.end)

        for i,signal_date in enumerate(dates,1):
            with get_connection() as conn:
                candidates=generate_candidates(
                    conn,signal_date,feature_config,backtest_config
                )
                for c in candidates:
                    cur=conn.execute(
                        """INSERT INTO backtest_signal(
                            backtest_run_id,stock_id,signal_date,alpha_score,
                            risk_score,net_score,similarity_score,feature_coverage,
                            dollar_volume,signal_strength,rating,reason
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                        RETURNING backtest_signal_id""",
                        (
                            run_id,c.stock_id,c.signal_date,c.alpha_score,
                            c.risk_score,c.net_score,c.similarity_score,
                            c.feature_coverage,c.dollar_volume,
                            c.signal_strength,c.rating,c.reason
                        )
                    )
                    signal_id=cur.fetchone()[0]
                    for horizon in backtest_config["forward_windows"]:
                        outcome=forward_outcome(
                            conn,c.stock_id,signal_date,horizon,
                            backtest_config["costs"]["slippage_bps"],
                            backtest_config["costs"]["commission_bps"]
                        )
                        if not outcome:
                            continue
                        conn.execute(
                            """INSERT INTO backtest_signal_outcome(
                                backtest_signal_id,horizon_days,entry_date,
                                entry_price,exit_date,exit_price,gross_return,
                                net_return,max_gain,max_drawdown,hit_20pct,
                                hit_50pct,hit_100pct
                            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (
                                signal_id,outcome.horizon_days,outcome.entry_date,
                                outcome.entry_price,outcome.exit_date,
                                outcome.exit_price,outcome.gross_return,
                                outcome.net_return,outcome.max_gain,
                                outcome.max_drawdown,outcome.hit_20pct,
                                outcome.hit_50pct,outcome.hit_100pct
                            )
                        )
            if i % 20 == 0 or i == len(dates):
                print(f"[PROGRESS] {i}/{len(dates)} {signal_date}")

        with get_connection() as conn:
            portfolio=simulate_portfolio(conn,run_id,backtest_config)
            rows=conn.execute(
                """SELECT bs.backtest_signal_id,
                          MAX(CASE WHEN bso.horizon_days=5 THEN bso.net_return END) return_5d,
                          MAX(CASE WHEN bso.horizon_days=20 THEN bso.net_return END) return_20d,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.net_return END) return_30d,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.max_gain END) max_gain_30d,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.max_drawdown END) max_drawdown_30d,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.hit_20pct END) hit_20pct,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.hit_50pct END) hit_50pct,
                          MAX(CASE WHEN bso.horizon_days=30 THEN bso.hit_100pct END) hit_100pct
                   FROM backtest_signal bs
                   LEFT JOIN backtest_signal_outcome bso
                     ON bso.backtest_signal_id=bs.backtest_signal_id
                   WHERE bs.backtest_run_id=?
                   GROUP BY bs.backtest_signal_id""",
                (run_id,)
            ).fetchall()
            summary=summarize_signals([dict(r) for r in rows])
            conn.execute(
                """INSERT INTO backtest_summary(
                    backtest_run_id,signal_count,avg_return_5d,avg_return_20d,
                    avg_return_30d,avg_max_gain_30d,avg_max_drawdown_30d,
                    hit_20pct_rate,hit_50pct_rate,hit_100pct_rate,
                    initial_capital,final_equity,portfolio_return,
                    portfolio_max_drawdown
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,summary["signal_count"],
                    summary.get("avg_return_5d"),
                    summary.get("avg_return_20d"),
                    summary.get("avg_return_30d"),
                    summary.get("avg_max_gain_30d"),
                    summary.get("avg_max_drawdown_30d"),
                    summary.get("hit_20pct_rate"),
                    summary.get("hit_50pct_rate"),
                    summary.get("hit_100pct_rate"),
                    portfolio.get("initial_capital"),
                    portfolio.get("final_equity"),
                    portfolio.get("total_return"),
                    portfolio.get("max_drawdown")
                )
            )
            conn.execute(
                """UPDATE backtest_run SET status='COMPLETED',
                   completed_at=CURRENT_TIMESTAMP WHERE backtest_run_id=?""",
                (run_id,)
            )
        print(f"[DONE] backtest_run_id={run_id}")
    except Exception as exc:
        with get_connection() as conn:
            conn.execute(
                """UPDATE backtest_run SET status='ERROR',error_message=?
                   WHERE backtest_run_id=?""",
                (str(exc),run_id)
            )
        traceback.print_exc()
        raise


if __name__=="__main__":
    main()
