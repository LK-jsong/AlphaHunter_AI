from __future__ import annotations


def future_outcomes(conn, stock_id: int, anchor_date: str) -> dict:
    anchor = conn.execute(
        """SELECT trade_date,close FROM stock_daily
           WHERE stock_id=? AND trade_date<=?
           ORDER BY trade_date DESC LIMIT 1""",
        (stock_id, anchor_date),
    ).fetchone()
    if not anchor:
        return {}

    future = conn.execute(
        """SELECT trade_date,close,high,low
           FROM stock_daily
           WHERE stock_id=? AND trade_date>?
           ORDER BY trade_date LIMIT 30""",
        (stock_id, anchor["trade_date"]),
    ).fetchall()
    if not future:
        return {}

    anchor_close = float(anchor["close"])

    def return_at(day: int):
        if len(future) < day:
            return None
        return float(future[day-1]["close"]) / anchor_close - 1

    highs = [float(r["high"]) for r in future]
    lows = [float(r["low"]) for r in future]
    max_gain = max(highs) / anchor_close - 1
    max_drawdown = min(lows) / anchor_close - 1

    return {
        "anchor_close": anchor_close,
        "return_5d": return_at(5),
        "return_10d": return_at(10),
        "return_20d": return_at(20),
        "return_30d": return_at(30),
        "max_gain_30d": max_gain,
        "max_drawdown_30d": max_drawdown,
        "hit_50pct_30d": int(max_gain >= 0.50),
        "hit_100pct_30d": int(max_gain >= 1.00),
        "available_days": len(future),
    }
