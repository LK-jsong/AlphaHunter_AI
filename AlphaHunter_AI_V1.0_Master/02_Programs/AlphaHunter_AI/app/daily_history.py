from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
import json
import math
import sqlite3
from typing import Iterable

import pandas as pd

from app.market_data import MarketDataError, MarketDataProvider
from app.market_features import calculate_market_features


@dataclass(frozen=True)
class DailyHistorySyncResult:
    job_run_id: int
    requested: int
    completed: int
    failed: int
    rows_read: int
    rows_written: int
    quality_issues: int
    final_through: str
    period: str
    errors: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def select_history_targets(
    conn: sqlite3.Connection,
    *,
    limit: int,
    tickers: Iterable[str] = (),
    all_active: bool = False,
    minimum_final_rows: int | None = None,
) -> list[sqlite3.Row]:
    normalized = tuple(dict.fromkeys(
        str(ticker).strip().upper() for ticker in tickers if str(ticker).strip()
    ))
    if normalized:
        placeholders = ",".join("?" for _ in normalized)
        return conn.execute(
            f"""
            SELECT sm.stock_id, sm.ticker FROM stock_master sm
            WHERE UPPER(ticker) IN ({placeholders})
            ORDER BY ticker COLLATE NOCASE
            """,
            normalized,
        ).fetchall()
    if limit < 1:
        raise ValueError("limit must be at least 1")
    incomplete_join = """
        LEFT JOIN (
            SELECT stock_id, COUNT(*) AS final_rows
            FROM stock_daily WHERE is_final=1 GROUP BY stock_id
        ) history_count ON history_count.stock_id=sm.stock_id
    """ if minimum_final_rows is not None else ""
    incomplete_condition = (
        "AND COALESCE(history_count.final_rows, 0) < ?"
        if minimum_final_rows is not None else ""
    )
    extra_parameters: tuple[int, ...] = (
        (minimum_final_rows,) if minimum_final_rows is not None else ()
    )
    if all_active:
        return conn.execute(
            f"""
            SELECT stock_id, ticker FROM stock_master
            {incomplete_join}
            WHERE is_active=1 {incomplete_condition}
            ORDER BY ticker COLLATE NOCASE
            LIMIT ?
            """,
            (*extra_parameters, limit),
        ).fetchall()
    return conn.execute(
        f"""
        WITH latest_score AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily GROUP BY stock_id
        )
        SELECT sm.stock_id, sm.ticker
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        {incomplete_join}
        LEFT JOIN latest_score ls ON ls.stock_id=st.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        WHERE sm.is_active=1 {incomplete_condition}
        ORDER BY COALESCE(sd.net_score, -1) DESC,
                 sm.ticker COLLATE NOCASE ASC
        LIMIT ?
        """,
        (*extra_parameters, limit),
    ).fetchall()


def _finite(value: object) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _quality_errors(row: pd.Series) -> list[tuple[str, str]]:
    values = {name: _finite(row.get(name)) for name in (
        "open", "high", "low", "close", "volume"
    )}
    issues: list[tuple[str, str]] = []
    if any(values[name] is None for name in ("open", "high", "low", "close")):
        issues.append(("MISSING_OHLC", "OHLC contains a missing or non-finite value."))
        return issues
    if any(values[name] <= 0 for name in ("open", "high", "low", "close")):
        issues.append(("NON_POSITIVE_PRICE", "OHLC contains a zero or negative price."))
    high = values["high"]
    low = values["low"]
    if high < max(values["open"], values["low"], values["close"]):
        issues.append(("INVALID_OHLC", "High is below open, low, or close."))
    if low > min(values["open"], values["high"], values["close"]):
        issues.append(("INVALID_OHLC", "Low is above open, high, or close."))
    if values["volume"] is None:
        issues.append(("MISSING_VOLUME", "Volume is missing or non-finite."))
    elif values["volume"] < 0:
        issues.append(("NEGATIVE_VOLUME", "Volume is negative."))
    return issues


def _record_issue(
    conn: sqlite3.Connection,
    job_run_id: int,
    stock_id: int,
    issue_type: str,
    message: str,
    *,
    issue_date: str | None = None,
    source_record: str | None = None,
    severity: str = "WARN",
) -> None:
    conn.execute(
        """
        INSERT INTO data_quality_issue(
            job_run_id, stock_id, table_name, issue_type, severity,
            issue_date, source_record, message
        ) VALUES(?,?,'stock_daily',?,?,?,?,?)
        """,
        (
            job_run_id, stock_id, issue_type, severity,
            issue_date, source_record, message,
        ),
    )


def reconcile_daily_history_issues(
    conn: sqlite3.Connection,
    minimum_rows: int,
) -> int:
    cursor = conn.execute(
        """
        UPDATE data_quality_issue
        SET resolved=1
        WHERE resolved=0 AND table_name='stock_daily'
          AND issue_type IN ('PROVIDER_ERROR','INSUFFICIENT_HISTORY')
          AND stock_id IN (
              SELECT stock_id FROM stock_daily
              WHERE is_final=1
              GROUP BY stock_id
              HAVING COUNT(*) >= ?
          )
        """,
        (minimum_rows,),
    )
    return int(cursor.rowcount)


def sync_daily_history(
    conn: sqlite3.Connection,
    provider: MarketDataProvider,
    targets: Iterable[sqlite3.Row],
    *,
    period: str,
    as_of: str | None = None,
    data_source: str,
    adjusted: bool = True,
    minimum_rows: int = 120,
) -> DailyHistorySyncResult:
    as_of_date = date.fromisoformat(as_of or date.today().isoformat())
    final_through = (as_of_date - timedelta(days=1)).isoformat()
    selected = list(targets)
    cursor = conn.execute(
        """
        INSERT INTO job_run(job_name, status, message)
        VALUES('SYNC_DAILY_HISTORY','RUNNING',?)
        RETURNING job_run_id
        """,
        (json.dumps({
            "requested": len(selected),
            "period": period,
            "final_through": final_through,
            "data_source": data_source,
        }),),
    )
    job_run_id = int(cursor.fetchone()[0])
    completed = failed = rows_read = rows_written = quality_issues = 0
    errors: list[str] = []

    for target in selected:
        stock_id = int(target["stock_id"])
        ticker = str(target["ticker"])
        try:
            raw = provider.history(ticker, period)
            frame = calculate_market_features(raw)
            frame = frame[frame["date"].astype(str) <= final_through].copy()
            rows_read += len(frame)
            valid_rows = []
            for _, row in frame.iterrows():
                trade_date = str(row["date"])
                issues = _quality_errors(row)
                for issue_type, message in issues:
                    _record_issue(
                        conn, job_run_id, stock_id, issue_type, message,
                        issue_date=trade_date,
                        source_record=f"{ticker}:{trade_date}",
                        severity="ERROR" if issue_type in {
                            "NON_POSITIVE_PRICE", "INVALID_OHLC", "NEGATIVE_VOLUME"
                        } else "WARN",
                    )
                    quality_issues += 1
                if any(issue_type in {
                    "MISSING_OHLC", "NON_POSITIVE_PRICE", "INVALID_OHLC",
                    "MISSING_VOLUME", "NEGATIVE_VOLUME",
                } for issue_type, _ in issues):
                    continue
                close = _finite(row.get("close"))
                adjusted_close = _finite(row.get("adjusted_close"))
                if adjusted and adjusted_close is None:
                    adjusted_close = close
                volume = _finite(row.get("volume"))
                valid_rows.append((
                    stock_id, trade_date,
                    _finite(row.get("open")), _finite(row.get("high")),
                    _finite(row.get("low")), close, adjusted_close, volume,
                    _finite(row.get("dollar_volume")),
                    _finite(row.get("volume_ratio_20d")),
                    _finite(row.get("return_1d")), _finite(row.get("return_5d")),
                    _finite(row.get("return_20d")),
                    int(row.get("breakout_20d", 0) or 0), data_source,
                ))
            conn.executemany(
                """
                INSERT INTO stock_daily(
                    stock_id, trade_date, open, high, low, close,
                    adjusted_close, volume, dollar_volume, volume_ratio_20d,
                    return_1d, return_5d, return_20d, breakout_20d,
                    data_source, is_final
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
                ON CONFLICT(stock_id, trade_date) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close,
                    adjusted_close=excluded.adjusted_close,
                    volume=excluded.volume,
                    dollar_volume=excluded.dollar_volume,
                    volume_ratio_20d=excluded.volume_ratio_20d,
                    return_1d=excluded.return_1d,
                    return_5d=excluded.return_5d,
                    return_20d=excluded.return_20d,
                    breakout_20d=excluded.breakout_20d,
                    data_source=excluded.data_source,
                    is_final=1,
                    created_at=CURRENT_TIMESTAMP
                """,
                valid_rows,
            )
            rows_written += len(valid_rows)
            completed += 1
            final_count = conn.execute(
                "SELECT COUNT(*) FROM stock_daily WHERE stock_id=? AND is_final=1",
                (stock_id,),
            ).fetchone()[0]
            if final_count < minimum_rows:
                _record_issue(
                    conn, job_run_id, stock_id, "INSUFFICIENT_HISTORY",
                    f"Only {final_count} final daily rows; required {minimum_rows}.",
                    issue_date=final_through,
                    source_record=ticker,
                )
                quality_issues += 1
        except (MarketDataError, ValueError, KeyError) as exc:
            failed += 1
            error = f"{ticker}: {exc}"
            errors.append(error)
            _record_issue(
                conn, job_run_id, stock_id, "PROVIDER_ERROR", str(exc),
                issue_date=final_through,
                source_record=ticker,
                severity="ERROR",
            )
            quality_issues += 1

    status = "SUCCESS" if failed == 0 else "PARTIAL" if completed else "FAILED"
    result = DailyHistorySyncResult(
        job_run_id=job_run_id,
        requested=len(selected),
        completed=completed,
        failed=failed,
        rows_read=rows_read,
        rows_written=rows_written,
        quality_issues=quality_issues,
        final_through=final_through,
        period=period,
        errors=tuple(errors[:25]),
    )
    reconcile_daily_history_issues(conn, minimum_rows)
    conn.execute(
        """
        UPDATE job_run
        SET finished_at=CURRENT_TIMESTAMP, status=?, rows_read=?,
            rows_written=?, message=?
        WHERE job_run_id=?
        """,
        (
            status, rows_read, rows_written,
            json.dumps(result.to_dict(), ensure_ascii=False), job_run_id,
        ),
    )
    return result
