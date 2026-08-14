from pathlib import Path
import sqlite3

import pandas as pd

from app.daily_history import (
    reconcile_daily_history_issues,
    select_history_targets,
    sync_daily_history,
)
from app.market_data import MarketDataError


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


class FakeProvider:
    def __init__(self, frames=None, errors=None):
        self.frames = frames or {}
        self.errors = errors or {}

    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame:
        if ticker in self.errors:
            raise MarketDataError(self.errors[ticker])
        return self.frames[ticker].copy()


def frame(rows) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["date", "open", "high", "low", "close", "volume"],
    )


def add_target(conn, ticker: str, net: float) -> int:
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker) VALUES(?)", (ticker,)
    ).lastrowid
    conn.execute(
        """
        INSERT INTO scan_target(
            stock_id, added_date, last_qualified_date,
            reference_trade_date, reference_price
        ) VALUES(?, '2026-07-30', '2026-07-30', '2026-07-30', 5)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, alpha_score, risk_score, net_score
        ) VALUES(?, '2026-07-30', ?, 10, ?)
        """,
        (stock_id, net, net),
    )
    return stock_id


def test_select_history_targets_prefers_highest_net_score():
    conn = connection()
    add_target(conn, "LOW", 10)
    add_target(conn, "HIGH", 90)

    rows = select_history_targets(conn, limit=1)

    assert [row["ticker"] for row in rows] == ["HIGH"]


def test_select_history_targets_can_resume_only_incomplete_histories():
    conn = connection()
    complete_id = add_target(conn, "COMPLETE", 90)
    add_target(conn, "INCOMPLETE", 80)
    conn.executemany(
        "INSERT INTO stock_daily(stock_id, trade_date, close) VALUES(?,?,5)",
        [(complete_id, f"2026-07-{day:02d}") for day in range(1, 4)],
    )

    rows = select_history_targets(conn, limit=10, minimum_final_rows=3)

    assert [row["ticker"] for row in rows] == ["INCOMPLETE"]


def test_sync_daily_history_saves_only_final_valid_adjusted_rows():
    conn = connection()
    stock_id = add_target(conn, "GOOD", 80)
    conn.execute(
        """
        INSERT INTO stock_daily(
            stock_id, trade_date, close, data_source, is_final
        ) VALUES(?, '2026-07-30', 99, 'moomoo-opend-screener', 0)
        """,
        (stock_id,),
    )
    provider = FakeProvider(frames={
        "GOOD": frame([
            ("2026-07-29", 4, 6, 3, 5, 1000),
            ("2026-07-30", 5, 7, 4, 6, 2000),
            ("2026-07-31", 6, 8, 5, 7, 3000),
        ])
    })

    result = sync_daily_history(
        conn,
        provider,
        select_history_targets(conn, limit=1),
        period="6mo",
        as_of="2026-07-31",
        data_source="moomoo-opend-qfq",
        adjusted=True,
        minimum_rows=2,
    )

    assert result.completed == 1
    assert result.rows_written == 2
    rows = conn.execute(
        """
        SELECT trade_date, close, adjusted_close, data_source, is_final
        FROM stock_daily WHERE stock_id=? ORDER BY trade_date
        """,
        (stock_id,),
    ).fetchall()
    assert [row["trade_date"] for row in rows] == ["2026-07-29", "2026-07-30"]
    assert rows[-1]["close"] == 6
    assert rows[-1]["adjusted_close"] == 6
    assert rows[-1]["data_source"] == "moomoo-opend-qfq"
    assert rows[-1]["is_final"] == 1
    job = conn.execute(
        "SELECT status, rows_written FROM job_run WHERE job_run_id=?",
        (result.job_run_id,),
    ).fetchone()
    assert tuple(job) == ("SUCCESS", 2)


def test_sync_daily_history_records_invalid_rows_and_provider_errors():
    conn = connection()
    bad_id = add_target(conn, "BAD", 80)
    fail_id = add_target(conn, "FAIL", 70)
    provider = FakeProvider(
        frames={"BAD": frame([("2026-07-30", 5, 4, 3, 6, 1000)])},
        errors={"FAIL": "history unavailable"},
    )

    result = sync_daily_history(
        conn,
        provider,
        select_history_targets(conn, limit=2),
        period="14d",
        as_of="2026-07-31",
        data_source="test",
        minimum_rows=1,
    )

    assert result.completed == 1
    assert result.failed == 1
    assert result.rows_written == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM stock_daily WHERE stock_id IN (?,?)",
        (bad_id, fail_id),
    ).fetchone()[0] == 0
    issue_types = {
        row[0] for row in conn.execute(
            "SELECT issue_type FROM data_quality_issue WHERE job_run_id=?",
            (result.job_run_id,),
        )
    }
    assert {"INVALID_OHLC", "INSUFFICIENT_HISTORY", "PROVIDER_ERROR"} <= issue_types
    assert conn.execute(
        "SELECT status FROM job_run WHERE job_run_id=?", (result.job_run_id,)
    ).fetchone()[0] == "PARTIAL"


def test_reconcile_resolves_recovered_provider_and_history_issues():
    conn = connection()
    stock_id = add_target(conn, "RECOVER", 80)
    conn.executemany(
        "INSERT INTO stock_daily(stock_id, trade_date, close) VALUES(?,?,5)",
        [(stock_id, f"2026-07-{day:02d}") for day in range(1, 4)],
    )
    conn.executemany(
        """
        INSERT INTO data_quality_issue(
            stock_id, table_name, issue_type, severity, message
        ) VALUES(?,'stock_daily',?,'ERROR','test')
        """,
        [(stock_id, "PROVIDER_ERROR"), (stock_id, "INSUFFICIENT_HISTORY")],
    )

    resolved = reconcile_daily_history_issues(conn, minimum_rows=3)

    assert resolved == 2
    assert conn.execute(
        "SELECT COUNT(*) FROM data_quality_issue WHERE resolved=0"
    ).fetchone()[0] == 0
