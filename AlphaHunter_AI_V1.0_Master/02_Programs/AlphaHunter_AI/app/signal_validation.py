from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import statistics

from app.backtest_engine.outcomes import forward_outcome
from app.schema_migrations import apply_schema_migrations


MODEL_VERSION = "signal-validation-v1"
HORIZONS = (5, 10, 20)


@dataclass(frozen=True)
class SignalValidationResult:
    as_of_date: str
    signal_count: int
    pending_count: int
    partial_count: int
    completed_count: int
    outcomes_written: int
    summaries_written: int

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _average(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _summary_rows(conn, as_of_date: str, horizon: int) -> list[tuple[str, str, list]]:
    rows = conn.execute(
        """SELECT ts.signal_type,soh.*
           FROM signal_outcome_horizon soh
           JOIN trade_signal ts ON ts.signal_id=soh.signal_id
           WHERE soh.horizon_days=? AND soh.exit_date<=?
             AND date(ts.signal_time)<?""",
        (horizon, as_of_date, as_of_date),
    ).fetchall()
    result = [("ALL", "ALL", rows)]
    signal_types = sorted({str(row["signal_type"]) for row in rows})
    result.extend(
        ("SIGNAL_TYPE", signal_type, [row for row in rows if row["signal_type"] == signal_type])
        for signal_type in signal_types
    )
    return result


def _save_summaries(conn, as_of_date: str) -> int:
    conn.execute(
        "DELETE FROM signal_validation_summary WHERE as_of_date=? AND model_version=?",
        (as_of_date, MODEL_VERSION),
    )
    total_signals = int(conn.execute(
        "SELECT COUNT(*) FROM trade_signal WHERE date(signal_time)<?",
        (as_of_date,),
    ).fetchone()[0])
    written = 0
    for horizon in HORIZONS:
        for segment_type, segment_value, rows in _summary_rows(conn, as_of_date, horizon):
            net_returns = [float(row["net_return"]) for row in rows]
            max_gains = [float(row["max_gain"]) for row in rows]
            max_drawdowns = [float(row["max_drawdown"]) for row in rows]
            count = len(rows)
            eligible = total_signals if segment_type == "ALL" else int(conn.execute(
                """SELECT COUNT(*) FROM trade_signal
                   WHERE date(signal_time)<? AND signal_type=?""",
                (as_of_date, segment_value),
            ).fetchone()[0])
            conn.execute(
                """INSERT INTO signal_validation_summary(
                    as_of_date,segment_type,segment_value,horizon_days,
                    eligible_count,evaluated_count,positive_count,
                    avg_return,median_return,positive_rate,avg_max_gain,
                    avg_max_drawdown,hit_20pct_rate,hit_50pct_rate,
                    hit_100pct_rate,model_version,generated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    as_of_date, segment_type, segment_value, horizon,
                    eligible, count, sum(value > 0 for value in net_returns),
                    _average(net_returns), statistics.median(net_returns) if net_returns else None,
                    _average([float(value > 0) for value in net_returns]),
                    _average(max_gains), _average(max_drawdowns),
                    _average([float(row["hit_20pct"]) for row in rows]),
                    _average([float(row["hit_50pct"]) for row in rows]),
                    _average([float(row["hit_100pct"]) for row in rows]),
                    MODEL_VERSION, _now(),
                ),
            )
            written += 1
    return written


def evaluate_signal_outcomes(
    conn,
    as_of_date: str,
    *,
    slippage_bps: float = 25.0,
    commission_bps: float = 0.0,
) -> SignalValidationResult:
    """Progressively finalize 5/10/20-bar outcomes without future leakage."""
    apply_schema_migrations(conn)
    signals = conn.execute(
        """SELECT signal_id,stock_id,date(signal_time) signal_date FROM trade_signal
           WHERE date(signal_time)<? ORDER BY signal_id""",
        (as_of_date,),
    ).fetchall()
    outcomes_written = 0
    for signal in signals:
        for horizon in HORIZONS:
            outcome = forward_outcome(
                conn, int(signal["stock_id"]), signal["signal_date"],
                horizon, slippage_bps, commission_bps, as_of_date,
            )
            if outcome is None:
                continue
            conn.execute(
                """INSERT INTO signal_outcome_horizon(
                    signal_id,horizon_days,entry_date,entry_price,exit_date,
                    exit_price,gross_return,net_return,max_gain,max_drawdown,
                    hit_20pct,hit_50pct,hit_100pct,evaluated_at,model_version
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(signal_id,horizon_days) DO UPDATE SET
                    entry_date=excluded.entry_date,entry_price=excluded.entry_price,
                    exit_date=excluded.exit_date,exit_price=excluded.exit_price,
                    gross_return=excluded.gross_return,net_return=excluded.net_return,
                    max_gain=excluded.max_gain,max_drawdown=excluded.max_drawdown,
                    hit_20pct=excluded.hit_20pct,hit_50pct=excluded.hit_50pct,
                    hit_100pct=excluded.hit_100pct,evaluated_at=excluded.evaluated_at,
                    model_version=excluded.model_version""",
                (
                    signal["signal_id"], horizon, outcome.entry_date, outcome.entry_price,
                    outcome.exit_date, outcome.exit_price, outcome.gross_return,
                    outcome.net_return, outcome.max_gain, outcome.max_drawdown,
                    outcome.hit_20pct, outcome.hit_50pct, outcome.hit_100pct,
                    _now(), MODEL_VERSION,
                ),
            )
            outcomes_written += 1

        horizon_rows = {
            int(row["horizon_days"]): row for row in conn.execute(
                """SELECT * FROM signal_outcome_horizon
                   WHERE signal_id=? AND exit_date<=?""",
                (signal["signal_id"], as_of_date),
            ).fetchall()
        }
        if not horizon_rows:
            continue
        longest = horizon_rows.get(20)
        status = "COMPLETED" if longest else "PARTIAL"
        conn.execute(
            """INSERT INTO signal_outcome(
                signal_id,return_5d,return_10d,return_20d,max_gain_20d,
                max_drawdown_20d,hit_20pct,hit_50pct,hit_100pct,
                evaluated_at,evaluation_status,model_version,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(signal_id) DO UPDATE SET
                return_5d=excluded.return_5d,return_10d=excluded.return_10d,
                return_20d=excluded.return_20d,max_gain_20d=excluded.max_gain_20d,
                max_drawdown_20d=excluded.max_drawdown_20d,
                hit_20pct=excluded.hit_20pct,hit_50pct=excluded.hit_50pct,
                hit_100pct=excluded.hit_100pct,evaluated_at=excluded.evaluated_at,
                evaluation_status=excluded.evaluation_status,
                model_version=excluded.model_version,updated_at=excluded.updated_at""",
            (
                signal["signal_id"],
                horizon_rows.get(5)["net_return"] if horizon_rows.get(5) else None,
                horizon_rows.get(10)["net_return"] if horizon_rows.get(10) else None,
                longest["net_return"] if longest else None,
                longest["max_gain"] if longest else None,
                longest["max_drawdown"] if longest else None,
                longest["hit_20pct"] if longest else None,
                longest["hit_50pct"] if longest else None,
                longest["hit_100pct"] if longest else None,
                _now(), status, MODEL_VERSION, _now(),
            ),
        )

    summaries_written = _save_summaries(conn, as_of_date)
    signal_count = len(signals)
    completed = int(conn.execute(
        """SELECT COUNT(DISTINCT soh.signal_id) FROM signal_outcome_horizon soh
           JOIN trade_signal ts ON ts.signal_id=soh.signal_id
           WHERE soh.horizon_days=20 AND soh.exit_date<=?
             AND date(ts.signal_time)<?""",
        (as_of_date, as_of_date),
    ).fetchone()[0])
    started = int(conn.execute(
        """SELECT COUNT(DISTINCT soh.signal_id) FROM signal_outcome_horizon soh
           JOIN trade_signal ts ON ts.signal_id=soh.signal_id
           WHERE soh.exit_date<=? AND date(ts.signal_time)<?""",
        (as_of_date, as_of_date),
    ).fetchone()[0])
    partial = started - completed
    return SignalValidationResult(
        as_of_date, signal_count, signal_count - partial - completed,
        partial, completed, outcomes_written, summaries_written,
    )
