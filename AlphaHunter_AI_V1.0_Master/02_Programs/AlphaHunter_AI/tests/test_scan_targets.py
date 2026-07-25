from pathlib import Path
import sqlite3

from app.scan_targets import ScanThresholds, update_scan_targets


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def add_stock(
    conn: sqlite3.Connection,
    ticker: str,
    close: float,
    dollar_volume: float,
    *,
    trade_date: str = "2026-07-24",
    active: int = 1,
) -> int:
    cursor = conn.execute(
        "INSERT INTO stock_master(ticker, is_active) VALUES(?, ?)",
        (ticker, active),
    )
    stock_id = cursor.lastrowid
    conn.execute(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, ?, ?, ?)
        """,
        (stock_id, trade_date, close, dollar_volume),
    )
    return stock_id


def test_second_update_adds_new_stock_and_removes_ineligible_stock():
    conn = connection()
    first_id = add_stock(conn, "FIRST", 2.0, 500_000)
    add_stock(conn, "EXPENSIVE", 3.0, 100_000)
    thresholds = ScanThresholds(max_price=2.5)

    first = update_scan_targets(
        conn,
        "2026-07-25",
        thresholds,
        scan_datetime="2026-07-25T01:00:00+00:00",
    )
    assert first.added == ("FIRST",)
    assert first.removed == ()

    second_id = add_stock(conn, "SECOND", 2.2, 600_000, trade_date="2026-07-25")
    conn.execute("UPDATE stock_master SET is_active=0 WHERE stock_id=?", (first_id,))
    second = update_scan_targets(
        conn,
        "2026-07-25",
        thresholds,
        scan_datetime="2026-07-25T02:00:00+00:00",
    )

    assert second.added == ("SECOND",)
    assert second.removed == ("FIRST",)
    assert [row["stock_id"] for row in conn.execute("SELECT stock_id FROM scan_target")] == [second_id]
    changes = conn.execute(
        """
        SELECT change_type, reason, scan_datetime
        FROM scan_target_change ORDER BY change_id
        """
    ).fetchall()
    assert [tuple(row) for row in changes] == [
        ("ADDED", "スキャン閾値を充足", "2026-07-25T01:00:00+00:00"),
        ("REMOVED", "非アクティブ銘柄", "2026-07-25T02:00:00+00:00"),
        ("ADDED", "スキャン閾値を充足", "2026-07-25T02:00:00+00:00"),
    ]
    assert conn.execute(
        "SELECT scan_datetime FROM scan_target WHERE stock_id=?", (second_id,)
    ).fetchone()[0] == "2026-07-25T02:00:00+00:00"


def test_unresolved_delisting_notice_excludes_until_compliance_is_regained():
    conn = connection()
    stock_id = add_stock(conn, "RISKY", 2.0, 500_000)
    thresholds = ScanThresholds()
    conn.execute(
        """
        INSERT INTO corporate_event(
            stock_id, event_time, available_time, event_type, title
        ) VALUES(?, ?, ?, 'DELISTING_NOTICE', 'Minimum bid price notice')
        """,
        (stock_id, "2026-07-20", "2026-07-20"),
    )

    excluded = update_scan_targets(conn, "2026-07-25", thresholds)
    assert excluded.added == ()

    conn.execute(
        """
        INSERT INTO corporate_event(
            stock_id, event_time, available_time, event_type, title
        ) VALUES(?, ?, ?, 'COMPLIANCE_REGAINED', 'Compliance regained')
        """,
        (stock_id, "2026-07-24", "2026-07-24"),
    )
    restored = update_scan_targets(conn, "2026-07-25", thresholds)
    assert restored.added == ("RISKY",)


def test_existing_target_keeps_original_added_date():
    conn = connection()
    add_stock(conn, "KEEP", 2.0, 500_000)
    thresholds = ScanThresholds()

    update_scan_targets(conn, "2026-07-24", thresholds)
    result = update_scan_targets(conn, "2026-07-25", thresholds)
    row = conn.execute(
        "SELECT added_date, last_qualified_date FROM scan_target"
    ).fetchone()

    assert result.retained == ("KEEP",)
    assert row["added_date"] == "2026-07-24"
    assert row["last_qualified_date"] == "2026-07-25"


def test_existing_target_is_removed_when_max_price_is_exceeded():
    conn = connection()
    stock_id = add_stock(conn, "HOLD", 2.0, 500_000)
    thresholds = ScanThresholds(max_price=3)
    update_scan_targets(conn, "2026-07-24", thresholds)
    conn.execute(
        """
        UPDATE stock_daily SET close=4
        WHERE stock_id=? AND trade_date='2026-07-24'
        """,
        (stock_id,),
    )

    result = update_scan_targets(conn, "2026-07-25", thresholds)

    assert result.removed == ("HOLD",)
    assert conn.execute("SELECT COUNT(*) FROM scan_target").fetchone()[0] == 0


def test_low_price_is_not_an_admission_filter():
    conn = connection()
    add_stock(conn, "LOWPRICE", 0.25, 500_000)

    result = update_scan_targets(
        conn,
        "2026-07-25",
        ScanThresholds(),
    )

    assert result.added == ("LOWPRICE",)


def test_low_dollar_volume_is_not_an_admission_filter():
    conn = connection()
    add_stock(conn, "LOWVOLUME", 2.0, 1)

    result = update_scan_targets(
        conn,
        "2026-07-25",
        ScanThresholds(max_price=10),
    )

    assert result.added == ("LOWVOLUME",)
