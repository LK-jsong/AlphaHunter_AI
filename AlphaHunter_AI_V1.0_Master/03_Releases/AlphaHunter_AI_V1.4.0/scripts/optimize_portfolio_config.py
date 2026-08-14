from __future__ import annotations

import argparse
import itertools
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backtest_engine.portfolio import simulate_portfolio
from app.db import get_connection


def objective(result: dict) -> float:
    total_return = result.get("total_return") or 0.0
    max_drawdown = abs(result.get("max_drawdown") or 0.0)
    trade_count = result.get("trade_count") or 0
    if trade_count < 5:
        return -999 + trade_count
    return round(total_return * 100.0 - max_drawdown * 60.0, 4)


def clear_portfolio_tables(conn, run_id: int) -> None:
    conn.execute("DELETE FROM backtest_equity_curve WHERE backtest_run_id=?", (run_id,))
    conn.execute("DELETE FROM backtest_trade WHERE backtest_run_id=?", (run_id,))


def evaluate(conn, run_id: int, config: dict) -> dict:
    clear_portfolio_tables(conn, run_id)
    result = simulate_portfolio(conn, run_id, config)
    result["trade_count"] = conn.execute(
        "SELECT COUNT(*) FROM backtest_trade WHERE backtest_run_id=?",
        (run_id,),
    ).fetchone()[0]
    result["objective"] = objective(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    config_path = ROOT / "config/backtest/backtest.json"
    base_config = json.loads(config_path.read_text(encoding="utf-8"))

    entry_sets = [
        ["WATCH", "TRIAL", "FOCUS"],
        ["TRIAL", "FOCUS"],
        ["FOCUS"],
    ]
    grid = {
        "holding_days": [5, 10, 15, 20, 30],
        "stop_loss_pct": [0.08, 0.12, 0.15, 0.20],
        "take_profit_pct": [0.20, 0.35, 0.50, 0.80],
        "position_size_pct": [0.05, 0.10, 0.15],
        "entry_ratings": entry_sets,
    }
    keys = list(grid)
    combinations = list(itertools.product(*(grid[key] for key in keys)))

    best = None
    best_config = None
    with get_connection() as conn:
        for index, values in enumerate(combinations, 1):
            config = deepcopy(base_config)
            pconf = config["portfolio"]
            for key, value in zip(keys, values):
                pconf[key] = value
            result = evaluate(conn, args.run_id, config)
            if best is None or result["objective"] > best["objective"]:
                best = result
                best_config = config
                print(
                    "[BEST] "
                    f"{index}/{len(combinations)} objective={result['objective']} "
                    f"return={result.get('total_return')} "
                    f"drawdown={result.get('max_drawdown')} "
                    f"trades={result.get('trade_count')} "
                    f"portfolio={pconf}"
                )

        if best_config:
            clear_portfolio_tables(conn, args.run_id)
            final = simulate_portfolio(conn, args.run_id, best_config)
            final["trade_count"] = conn.execute(
                "SELECT COUNT(*) FROM backtest_trade WHERE backtest_run_id=?",
                (args.run_id,),
            ).fetchone()[0]
            best = final | {"objective": objective(final)}

    if best is None or best_config is None:
        raise SystemExit("No portfolio optimization result.")

    print("[RESULT]")
    print(json.dumps({"summary": best, "portfolio": best_config["portfolio"]}, indent=2))

    if args.write:
        config_path.write_text(json.dumps(best_config, indent=2) + "\n", encoding="utf-8")
        print(f"[WRITE] {config_path}")


if __name__ == "__main__":
    main()
