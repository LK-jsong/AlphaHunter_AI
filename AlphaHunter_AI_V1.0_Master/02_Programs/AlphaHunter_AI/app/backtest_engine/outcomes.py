from __future__ import annotations
from app.backtest_engine.models import ForwardOutcome

def forward_outcome(
    conn,
    stock_id: int,
    signal_date: str,
    horizon_days: int,
    slippage_bps: float = 0.0,
    commission_bps: float = 0.0,
) -> ForwardOutcome | None:
    entry = conn.execute(
        """SELECT trade_date,open,close FROM stock_daily
           WHERE stock_id=? AND trade_date>?
           ORDER BY trade_date LIMIT 1""",
        (stock_id, signal_date),
    ).fetchone()
    if not entry:
        return None

    rows = conn.execute(
        """SELECT trade_date,open,high,low,close FROM stock_daily
           WHERE stock_id=? AND trade_date>=?
           ORDER BY trade_date LIMIT ?""",
        (stock_id, entry["trade_date"], horizon_days),
    ).fetchall()
    if not rows:
        return None

    entry_price = float(entry["open"] or entry["close"])
    entry_price *= 1 + slippage_bps / 10000.0
    exit_row = rows[-1]
    exit_price = float(exit_row["close"]) * (1 - slippage_bps / 10000.0)
    gross_return = exit_price / entry_price - 1
    net_return = gross_return - 2 * commission_bps / 10000.0
    max_gain = max(float(r["high"]) for r in rows) / entry_price - 1
    max_drawdown = min(float(r["low"]) for r in rows) / entry_price - 1

    return ForwardOutcome(
        horizon_days=horizon_days,
        entry_date=entry["trade_date"],
        entry_price=entry_price,
        exit_date=exit_row["trade_date"],
        exit_price=exit_price,
        gross_return=gross_return,
        net_return=net_return,
        max_gain=max_gain,
        max_drawdown=max_drawdown,
        hit_20pct=int(max_gain >= 0.20),
        hit_50pct=int(max_gain >= 0.50),
        hit_100pct=int(max_gain >= 1.00),
    )
