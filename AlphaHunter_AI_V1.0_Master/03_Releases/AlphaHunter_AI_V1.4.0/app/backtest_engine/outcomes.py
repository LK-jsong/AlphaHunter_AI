from __future__ import annotations
from app.backtest_engine.models import ForwardOutcome

def forward_outcome(
    conn,
    stock_id: int,
    signal_date: str,
    horizon_days: int,
    slippage_bps: float = 0.0,
    commission_bps: float = 0.0,
    as_of_date: str | None = None,
) -> ForwardOutcome | None:
    as_of_filter = " AND trade_date<=?" if as_of_date else ""
    entry_params: tuple = (stock_id, signal_date, as_of_date) if as_of_date else (stock_id, signal_date)
    entry = conn.execute(
        f"""SELECT trade_date,open,close FROM stock_daily
            WHERE stock_id=? AND trade_date>?
              AND COALESCE(is_final,1)=1{as_of_filter}
            ORDER BY trade_date LIMIT 1""",
        entry_params,
    ).fetchone()
    if not entry:
        return None

    row_params: tuple = (
        (stock_id, entry["trade_date"], as_of_date, horizon_days)
        if as_of_date else (stock_id, entry["trade_date"], horizon_days)
    )
    rows = conn.execute(
        f"""SELECT trade_date,open,high,low,close FROM stock_daily
            WHERE stock_id=? AND trade_date>=?
              AND COALESCE(is_final,1)=1{as_of_filter}
            ORDER BY trade_date LIMIT ?""",
        row_params,
    ).fetchall()
    if len(rows) < horizon_days:
        return None

    entry_price = float(entry["open"] or entry["close"])
    if entry_price <= 0:
        return None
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
