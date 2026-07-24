from __future__ import annotations

import argparse
import itertools
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backtest_engine import forward_outcome
from app.backtest_engine.calendar import trading_dates
from app.backtest_engine.metrics import summarize_signals
from app.backtest_engine.scoring import build_signal_strength, signal_rating
from app.case_engine import build_feature_vector
from app.db import get_connection


def score_objective(summary: dict) -> float:
    signal_count = summary.get("signal_count", 0)
    if signal_count < 5:
        return -999.0 + signal_count
    avg_return = summary.get("avg_return_20d") or 0.0
    hit_20 = summary.get("hit_20pct_rate") or 0.0
    drawdown = abs(summary.get("avg_max_drawdown") or 0.0)
    return avg_return * 100.0 + hit_20 * 20.0 - drawdown * 25.0


def precompute_rows(conn, start: str, end: str, config: dict) -> list[dict]:
    dates = set(trading_dates(conn, start, end))
    rows = conn.execute(
        """
        SELECT sm.stock_id, sm.ticker, sd.trade_date, sd.close, sd.dollar_volume,
               sc.alpha_score, sc.risk_score, sc.net_score
        FROM score_daily sc
        JOIN stock_master sm ON sm.stock_id=sc.stock_id
        JOIN stock_daily sd ON sd.stock_id=sc.stock_id AND sd.trade_date=sc.score_date
        WHERE sc.score_date BETWEEN ? AND ?
        ORDER BY sd.trade_date, sm.ticker
        """,
        (start, end),
    ).fetchall()

    result = []
    for row in rows:
        signal_date = row["trade_date"]
        if signal_date not in dates:
            continue
        vector = build_feature_vector(conn, row["stock_id"], row["ticker"], signal_date)
        outcomes = {}
        for horizon in config["forward_windows"]:
            outcome = forward_outcome(
                conn,
                row["stock_id"],
                signal_date,
                horizon,
                config["costs"]["slippage_bps"],
                config["costs"]["commission_bps"],
            )
            if not outcome:
                continue
            outcomes[f"return_{horizon}d"] = outcome.net_return
            if horizon == 30:
                outcomes["max_gain_30d"] = outcome.max_gain
                outcomes["max_drawdown_30d"] = outcome.max_drawdown
                outcomes["hit_20pct"] = outcome.hit_20pct
                outcomes["hit_50pct"] = outcome.hit_50pct
                outcomes["hit_100pct"] = outcome.hit_100pct
        result.append(
            {
                "stock_id": row["stock_id"],
                "ticker": row["ticker"],
                "signal_date": signal_date,
                "close": float(row["close"] or 0),
                "dollar_volume": float(row["dollar_volume"] or 0),
                "alpha_score": float(row["alpha_score"] or 0),
                "risk_score": float(row["risk_score"] or 0),
                "net_score": float(row["net_score"] or 0),
                "feature_coverage": vector.coverage,
                "similarity_score": 0.0,
                "outcomes": outcomes,
            }
        )
    return result


def evaluate(precomputed: list[dict], config: dict) -> dict:
    rules = config["signal_rules"]
    grouped: dict[str, list[dict]] = {}
    for row in precomputed:
        if row["close"] > float(rules.get("max_entry_price", 100)):
            continue
        if row["dollar_volume"] < float(rules["min_dollar_volume"]):
            continue
        if row["alpha_score"] < float(rules["min_alpha_score"]):
            continue
        if row["risk_score"] > float(rules["max_risk_score"]):
            continue
        if row["net_score"] < float(rules["min_net_score"]):
            continue
        if row["similarity_score"] < float(rules["min_similarity"]):
            continue
        if row["feature_coverage"] < float(rules["min_feature_coverage"]):
            continue
        signal_strength = build_signal_strength(
            row["alpha_score"],
            row["risk_score"],
            row["net_score"],
            row["similarity_score"],
            row["feature_coverage"],
        )
        candidate = dict(row)
        candidate["signal_strength"] = signal_strength
        candidate["rating"] = signal_rating(signal_strength, row["risk_score"])
        grouped.setdefault(row["signal_date"], []).append(candidate)

    rows = []
    signal_id = 1
    for signal_date in sorted(grouped):
        daily = sorted(grouped[signal_date], key=lambda item: item["signal_strength"], reverse=True)
        for candidate in daily[: int(rules["max_daily_candidates"])]:
            result = {"backtest_signal_id": signal_id}
            result.update(candidate["outcomes"])
            rows.append(result)
            signal_id += 1
    summary = summarize_signals(rows)
    summary["objective"] = round(score_objective(summary), 4)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", required=True)
    parser.add_argument("--max-price", type=float, default=100.0)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    feature_config = json.loads((ROOT / "config/case/features.json").read_text(encoding="utf-8"))
    base_config_path = ROOT / "config/backtest/backtest.json"
    base_config = json.loads(base_config_path.read_text(encoding="utf-8"))

    grid = {
        "min_alpha_score": [10, 15, 20, 25],
        "max_risk_score": [65, 75, 85],
        "min_net_score": [5, 10, 15],
        "min_similarity": [0],
        "min_feature_coverage": [0.20, 0.25],
        "min_dollar_volume": [0, 100000, 250000],
    }

    best = None
    best_config = None
    combinations = list(itertools.product(*(grid[key] for key in grid)))

    with get_connection() as conn:
        precomputed = precompute_rows(conn, args.start, args.end, base_config)

    print(f"[INFO] precomputed rows={len(precomputed)}")
    for index, values in enumerate(combinations, 1):
        config = deepcopy(base_config)
        rules = config["signal_rules"]
        for key, value in zip(grid, values):
            rules[key] = value
        rules["max_entry_price"] = args.max_price

        summary = evaluate(precomputed, config)
        if best is None or summary["objective"] > best["objective"]:
            best = summary
            best_config = config
            print(
                "[BEST] "
                f"{index}/{len(combinations)} objective={summary['objective']} "
                f"signals={summary.get('signal_count', 0)} "
                f"avg20={summary.get('avg_return_20d')} "
                f"rules={rules}"
            )

    if best is None or best_config is None:
        raise SystemExit("No optimization result.")

    print("[RESULT]")
    print(json.dumps({"summary": best, "signal_rules": best_config["signal_rules"]}, indent=2))

    if args.write:
        base_config_path.write_text(json.dumps(best_config, indent=2) + "\n", encoding="utf-8")
        print(f"[WRITE] {base_config_path}")


if __name__ == "__main__":
    main()
