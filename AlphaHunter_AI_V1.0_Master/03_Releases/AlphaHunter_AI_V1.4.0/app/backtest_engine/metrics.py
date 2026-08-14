from __future__ import annotations
import math
import statistics

def summarize_signals(rows: list[dict]) -> dict:
    if not rows:
        return {
            "signal_count": 0,
            "avg_return_5d": None,
            "avg_return_20d": None,
            "hit_20pct_rate": None,
            "hit_50pct_rate": None,
            "hit_100pct_rate": None,
            "avg_max_drawdown": None,
        }

    def avg(key):
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        return statistics.fmean(vals) if vals else None

    return {
        "signal_count": len(rows),
        "avg_return_5d": avg("return_5d"),
        "avg_return_20d": avg("return_20d"),
        "avg_return_30d": avg("return_30d"),
        "avg_max_gain_30d": avg("max_gain_30d"),
        "avg_max_drawdown": avg("max_drawdown_30d"),
        "hit_20pct_rate": avg("hit_20pct"),
        "hit_50pct_rate": avg("hit_50pct"),
        "hit_100pct_rate": avg("hit_100pct"),
    }

def sharpe_ratio(daily_returns: list[float], periods: int = 252) -> float | None:
    if len(daily_returns) < 2:
        return None
    std = statistics.stdev(daily_returns)
    if std == 0:
        return None
    return statistics.fmean(daily_returns) / std * math.sqrt(periods)
