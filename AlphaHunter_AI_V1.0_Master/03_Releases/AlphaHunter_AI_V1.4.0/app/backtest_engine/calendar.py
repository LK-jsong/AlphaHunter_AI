from __future__ import annotations

def trading_dates(conn, start_date: str, end_date: str) -> list[str]:
    rows = conn.execute(
        """SELECT DISTINCT trade_date FROM stock_daily
           WHERE trade_date BETWEEN ? AND ?
           ORDER BY trade_date""",
        (start_date, end_date),
    ).fetchall()
    return [r["trade_date"] for r in rows]
