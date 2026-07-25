from pathlib import Path
import sqlite3

import pytest

from app.scan_targets import ScanThresholds
from app.web_dashboard import dashboard_payload, run_scan, validate_thresholds


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def test_dashboard_payload_returns_summary_and_ranked_targets():
    conn = connection()
    first = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('AAA','Alpha Inc','NASDAQ')"
    ).lastrowid
    second = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('BBB','Beta Inc','NYSE')"
    ).lastrowid
    for stock_id, ticker, net in [(first, "AAA", 72), (second, "BBB", 51)]:
        conn.execute(
            """
            INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
            VALUES(?, '2026-07-25', 12, 900000)
            """,
            (stock_id,),
        )
        conn.execute(
            """
            INSERT INTO score_daily(
                stock_id, score_date, alpha_score, risk_score, net_score, rating
            ) VALUES(?, '2026-07-25', ?, 20, ?, 'FOCUS')
            """,
            (stock_id, net + 9, net),
        )
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date, reference_trade_date,
                reference_price, reference_dollar_volume
            ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', 12, 900000)
            """,
            (stock_id,),
        )
        conn.execute(
            """
            INSERT INTO scan_target_change(stock_id, change_date, change_type, reason)
            VALUES(?, '2026-07-25', 'ADDED', 'スキャン閾値を充足')
            """,
            (stock_id,),
        )

    payload = dashboard_payload(conn, "2026-07-25")

    assert payload["summary"] == {
        "targets": 2,
        "added": 2,
        "removed": 0,
        "evaluated": 2,
    }
    assert [row["ticker"] for row in payload["results"]] == ["AAA", "BBB"]
    assert payload["results"][0]["checks"] == {
        "listed": True,
        "warning_free": True,
        "data_current": True,
    }


def test_scan_run_persists_thresholds_and_historical_results():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('HIST','History Inc','NASDAQ')"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, '2026-07-25', 5, 750000)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, alpha_score, risk_score, net_score, rating
        ) VALUES(?, '2026-07-25', 80, 20, 71, 'FOCUS')
        """,
        (stock_id,),
    )
    first_thresholds = ScanThresholds(10)
    first = run_scan(conn, first_thresholds, "2026-07-25")
    first_scan_datetime = conn.execute(
        "SELECT scan_datetime FROM scan_run WHERE run_id=?",
        (first["run_id"],),
    ).fetchone()[0]
    assert first_scan_datetime == first["scan_datetime"]
    assert conn.execute(
        "SELECT scan_datetime FROM scan_run_result WHERE run_id=?",
        (first["run_id"],),
    ).fetchone()[0] == first_scan_datetime

    conn.execute(
        "UPDATE score_daily SET net_score=12 WHERE stock_id=?",
        (stock_id,),
    )
    second = run_scan(
        conn,
        ScanThresholds(20),
        "2026-07-25",
    )

    latest = dashboard_payload(conn, "2026-07-25")
    historical = dashboard_payload(conn, "2026-07-25", first["run_id"])

    assert latest["run_id"] == second["run_id"]
    assert latest["thresholds"]["max_price"] == 20
    assert "min_price" not in latest["thresholds"]
    assert latest["results"][0]["net"] == 12
    assert historical["thresholds"] == {"max_price": 10.0}
    assert historical["results"][0]["net"] == 71
    assert historical["scan_datetime"] == first_scan_datetime
    assert historical["results"][0]["scan_datetime"] == first_scan_datetime
    assert historical["is_historical"] is True
    assert [item["run_id"] for item in historical["history"]] == [
        second["run_id"],
        first["run_id"],
    ]


def test_threshold_validation_rejects_negative_max_price():
    with pytest.raises(ValueError, match="max_price"):
        validate_thresholds({"max_price": -1})

    validated = validate_thresholds({"max_price": ""})
    assert validated.max_price is None
