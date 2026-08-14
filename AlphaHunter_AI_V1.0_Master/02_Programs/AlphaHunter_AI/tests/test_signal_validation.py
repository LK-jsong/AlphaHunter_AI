from datetime import date, timedelta
from pathlib import Path
import sqlite3

import pytest

from app.signal_validation import evaluate_signal_outcomes


ROOT = Path(__file__).resolve().parents[1]


def connection():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def seed_signal(conn, *, ticker="TEST", status="SUPERSEDED") -> int:
    stock_id = conn.execute(
        """INSERT INTO stock_master(ticker,company_name,exchange)
           VALUES(?,?,'NASDAQ') RETURNING stock_id""",
        (ticker, ticker),
    ).fetchone()[0]
    signal_id = conn.execute(
        """INSERT INTO trade_signal(
            stock_id,signal_time,signal_type,alpha_score,risk_score,status
        ) VALUES(?,'2026-01-01T23:00:00+00:00','SCAN_TRIAL',70,30,?)
        RETURNING signal_id""",
        (stock_id, status),
    ).fetchone()[0]
    first = date(2026, 1, 2)
    for offset in range(20):
        trade_date = (first + timedelta(days=offset)).isoformat()
        close = 100.0 + offset
        conn.execute(
            """INSERT INTO stock_daily(
                stock_id,trade_date,open,high,low,close,adjusted_close,
                volume,data_source,is_final
            ) VALUES(?,?,?,?,?,?,?,?,?,1)""",
            (stock_id, trade_date, 100.0 if offset == 0 else close - 0.5,
             close + 1, 99.0, close, close, 1000, "test"),
        )
    return signal_id


def test_only_mature_horizons_are_finalized_without_future_leakage():
    conn = connection()
    signal_id = seed_signal(conn)

    result = evaluate_signal_outcomes(
        conn, "2026-01-07", slippage_bps=0, commission_bps=0
    )

    rows = conn.execute(
        "SELECT horizon_days,exit_date FROM signal_outcome_horizon WHERE signal_id=?",
        (signal_id,),
    ).fetchall()
    assert [(row["horizon_days"], row["exit_date"]) for row in rows] == [(5, "2026-01-06")]
    outcome = conn.execute(
        "SELECT * FROM signal_outcome WHERE signal_id=?", (signal_id,)
    ).fetchone()
    assert outcome["evaluation_status"] == "PARTIAL"
    assert outcome["return_5d"] == pytest.approx(0.04)
    assert outcome["return_10d"] is None
    assert result.partial_count == 1
    assert result.completed_count == 0


def test_twenty_day_completion_is_idempotent_and_summarizes_accuracy():
    conn = connection()
    signal_id = seed_signal(conn)

    first = evaluate_signal_outcomes(
        conn, "2026-01-22", slippage_bps=0, commission_bps=0
    )
    second = evaluate_signal_outcomes(
        conn, "2026-01-22", slippage_bps=0, commission_bps=0
    )

    assert first.completed_count == second.completed_count == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM signal_outcome_horizon WHERE signal_id=?", (signal_id,)
    ).fetchone()[0] == 3
    outcome = conn.execute(
        "SELECT * FROM signal_outcome WHERE signal_id=?", (signal_id,)
    ).fetchone()
    assert outcome["evaluation_status"] == "COMPLETED"
    assert outcome["return_20d"] == pytest.approx(0.19)
    summary = conn.execute(
        """SELECT * FROM signal_validation_summary
           WHERE as_of_date='2026-01-22' AND segment_type='ALL'
             AND horizon_days=20"""
    ).fetchone()
    assert summary["eligible_count"] == 1
    assert summary["evaluated_count"] == 1
    assert summary["positive_rate"] == 1.0
    assert summary["avg_return"] == pytest.approx(0.19)
