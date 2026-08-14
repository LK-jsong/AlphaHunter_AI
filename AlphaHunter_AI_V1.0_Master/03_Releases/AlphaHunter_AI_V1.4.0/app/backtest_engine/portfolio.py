from __future__ import annotations
from dataclasses import dataclass

from app.backtest_engine.calendar import trading_dates

@dataclass
class Position:
    stock_id: int
    ticker: str
    entry_date: str
    entry_price: float
    shares: float
    capital: float
    max_price: float
    min_price: float

def simulate_portfolio(conn, run_id: int, config: dict) -> dict:
    pconf = config["portfolio"]
    entry_ratings = tuple(pconf.get("entry_ratings", ["FOCUS", "TRIAL"]))
    capital = float(pconf["initial_capital"])
    cash = capital
    positions: list[Position] = []
    equity_curve = []

    run = conn.execute(
        "SELECT start_date,end_date FROM backtest_run WHERE backtest_run_id=?",
        (run_id,),
    ).fetchone()
    if not run:
        return {}

    dates = trading_dates(conn, run["start_date"], run["end_date"])

    for d in dates:

        # Exit positions reaching holding days, stop loss or take profit.
        still_open = []
        for pos in positions:
            bars = conn.execute(
                """SELECT trade_date,high,low,close FROM stock_daily
                   WHERE stock_id=? AND trade_date>=?
                   AND trade_date<=? ORDER BY trade_date""",
                (pos.stock_id, pos.entry_date, d),
            ).fetchall()
            if not bars:
                still_open.append(pos)
                continue
            pos.max_price = max(pos.max_price, max(float(b["high"]) for b in bars))
            pos.min_price = min(pos.min_price, min(float(b["low"]) for b in bars))
            last = bars[-1]
            current = float(last["close"])
            held_days = len(bars)
            realized = current / pos.entry_price - 1
            stop_hit = min(float(b["low"]) for b in bars) / pos.entry_price - 1 <= -float(pconf["stop_loss_pct"])
            take_hit = max(float(b["high"]) for b in bars) / pos.entry_price - 1 >= float(pconf["take_profit_pct"])
            should_exit = held_days >= int(pconf["holding_days"]) or stop_hit or take_hit
            if should_exit:
                exit_reason = "TIME_EXIT"
                if stop_hit:
                    exit_reason = "STOP_LOSS"
                elif take_hit:
                    exit_reason = "TAKE_PROFIT"
                cash += pos.shares * current
                conn.execute(
                    """UPDATE backtest_trade SET exit_date=?,exit_price=?,
                       exit_reason=?,realized_return=?
                       WHERE backtest_run_id=? AND stock_id=? AND entry_date=?
                         AND exit_date IS NULL""",
                    (
                        d, current,
                        exit_reason,
                        realized,
                        run_id, pos.stock_id, pos.entry_date,
                    ),
                )
            else:
                still_open.append(pos)
        positions = still_open

        signals = conn.execute(
            """SELECT bs.*,sm.ticker FROM backtest_signal bs
               JOIN stock_master sm ON sm.stock_id=bs.stock_id
               WHERE bs.backtest_run_id=? AND bs.signal_date=?
               ORDER BY bs.signal_strength DESC""",
            (run_id, d),
        ).fetchall()
        signals = [s for s in signals if s["rating"] in entry_ratings]

        for s in signals:
            if len(positions) >= int(pconf["max_positions"]):
                break
            if any(p.stock_id == s["stock_id"] for p in positions):
                continue
            entry = conn.execute(
                """SELECT trade_date,open,close FROM stock_daily
                   WHERE stock_id=? AND trade_date>?
                   ORDER BY trade_date LIMIT 1""",
                (s["stock_id"], d),
            ).fetchone()
            if not entry:
                continue
            allocation = min(
                cash,
                capital * float(pconf["position_size_pct"]),
            )
            if allocation <= 0:
                break
            price = float(entry["open"] or entry["close"])
            shares = allocation / price
            cash -= allocation
            pos = Position(
                stock_id=s["stock_id"], ticker=s["ticker"],
                entry_date=entry["trade_date"], entry_price=price,
                shares=shares, capital=allocation,
                max_price=price, min_price=price,
            )
            positions.append(pos)
            conn.execute(
                """INSERT INTO backtest_trade(
                    backtest_run_id,stock_id,signal_date,entry_date,
                    entry_price,shares,capital_allocated
                ) VALUES(?,?,?,?,?,?,?)""",
                (
                    run_id, s["stock_id"], d, entry["trade_date"],
                    price, shares, allocation,
                ),
            )

        market_value = 0.0
        for pos in positions:
            bar = conn.execute(
                """SELECT close FROM stock_daily
                   WHERE stock_id=? AND trade_date<=?
                   ORDER BY trade_date DESC LIMIT 1""",
                (pos.stock_id, d),
            ).fetchone()
            market_value += pos.shares * float(bar["close"]) if bar else pos.capital
        equity = cash + market_value
        equity_curve.append((d, equity, cash, market_value, len(positions)))
        conn.execute(
            """INSERT INTO backtest_equity_curve(
                backtest_run_id,trade_date,equity,cash,market_value,open_positions
            ) VALUES(?,?,?,?,?,?)
            ON CONFLICT(backtest_run_id,trade_date) DO UPDATE SET
                equity=excluded.equity,cash=excluded.cash,
                market_value=excluded.market_value,
                open_positions=excluded.open_positions""",
            (run_id, d, equity, cash, market_value, len(positions)),
        )

    if not equity_curve:
        return {}

    equities = [x[1] for x in equity_curve]
    peak = equities[0]
    max_dd = 0.0
    for e in equities:
        peak = max(peak, e)
        dd = e / peak - 1
        max_dd = min(max_dd, dd)

    total_return = equities[-1] / capital - 1
    return {
        "initial_capital": capital,
        "final_equity": equities[-1],
        "total_return": total_return,
        "max_drawdown": max_dd,
        "days": len(equity_curve),
    }
