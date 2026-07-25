from __future__ import annotations

import sqlite3


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_column(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    definition: str,
) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def apply_schema_migrations(conn: sqlite3.Connection) -> None:
    """Bring older local SQLite databases up to the current MVP design schema."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stock_master'"
    ).fetchone():
        return

    _add_column(conn, "stock_master", "currency", "TEXT NOT NULL DEFAULT 'USD'")
    _add_column(conn, "stock_master", "ipo_date", "TEXT")
    _add_column(conn, "stock_master", "delisted_date", "TEXT")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS scan_target (
            stock_id INTEGER PRIMARY KEY,
            added_date TEXT NOT NULL,
            last_qualified_date TEXT NOT NULL,
            reference_trade_date TEXT NOT NULL,
            reference_price REAL NOT NULL,
            reference_dollar_volume REAL NOT NULL DEFAULT 0,
            scan_datetime TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
        );
        CREATE INDEX IF NOT EXISTS idx_scan_target_qualified_date
        ON scan_target(last_qualified_date);
        CREATE TABLE IF NOT EXISTS scan_target_change (
            change_id INTEGER PRIMARY KEY AUTOINCREMENT,
            stock_id INTEGER NOT NULL,
            change_date TEXT NOT NULL,
            change_type TEXT NOT NULL CHECK (change_type IN ('ADDED','REMOVED')),
            reason TEXT NOT NULL,
            scan_datetime TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(stock_id, change_date, change_type),
            FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
        );
        CREATE INDEX IF NOT EXISTS idx_scan_target_change_date
        ON scan_target_change(change_date, change_type);
        CREATE TABLE IF NOT EXISTS scan_run (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_date TEXT NOT NULL,
            scan_datetime TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            min_price REAL NOT NULL,
            max_price REAL,
            min_dollar_volume REAL NOT NULL,
            min_market_cap REAL NOT NULL,
            max_market_age_days INTEGER NOT NULL,
            target_count INTEGER NOT NULL,
            added_count INTEGER NOT NULL,
            removed_count INTEGER NOT NULL,
            evaluated_count INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'COMPLETED'
        );
        CREATE INDEX IF NOT EXISTS idx_scan_run_completed
        ON scan_run(completed_at DESC);
        CREATE TABLE IF NOT EXISTS scan_run_result (
            run_id INTEGER NOT NULL,
            stock_id INTEGER NOT NULL,
            rank_no INTEGER NOT NULL,
            scan_datetime TEXT NOT NULL,
            ticker TEXT NOT NULL,
            company_name TEXT NOT NULL,
            exchange TEXT NOT NULL,
            price REAL NOT NULL,
            alpha_score REAL NOT NULL,
            risk_score REAL NOT NULL,
            net_score REAL NOT NULL,
            dollar_volume REAL NOT NULL,
            rating TEXT NOT NULL,
            target_status TEXT NOT NULL,
            added_date TEXT NOT NULL,
            last_qualified_date TEXT NOT NULL,
            score_date TEXT,
            market_date TEXT,
            explanation TEXT NOT NULL,
            is_listed INTEGER NOT NULL CHECK (is_listed IN (0,1)),
            warning_free INTEGER NOT NULL CHECK (warning_free IN (0,1)),
            data_current INTEGER NOT NULL CHECK (data_current IN (0,1)),
            PRIMARY KEY (run_id, stock_id),
            FOREIGN KEY (run_id) REFERENCES scan_run(run_id),
            FOREIGN KEY (stock_id) REFERENCES stock_master(stock_id)
        );
        CREATE INDEX IF NOT EXISTS idx_scan_run_result_rank
        ON scan_run_result(run_id, rank_no);
        """
    )
    _add_column(conn, "scan_target", "scan_datetime", "TEXT")
    _add_column(conn, "scan_target_change", "scan_datetime", "TEXT")
    _add_column(conn, "scan_run", "scan_datetime", "TEXT")
    _add_column(conn, "scan_run_result", "scan_datetime", "TEXT")
    conn.execute(
        """
        UPDATE scan_target
        SET scan_datetime=COALESCE(scan_datetime, updated_at, added_date || 'T00:00:00')
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_target_change
        SET scan_datetime=COALESCE(
            scan_datetime, created_at, change_date || 'T00:00:00'
        )
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run
        SET scan_datetime=COALESCE(scan_datetime, completed_at, started_at)
        WHERE scan_datetime IS NULL
        """
    )
    conn.execute(
        """
        UPDATE scan_run_result
        SET scan_datetime=(
            SELECT sr.scan_datetime FROM scan_run sr
            WHERE sr.run_id=scan_run_result.run_id
        )
        WHERE scan_datetime IS NULL
        """
    )
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_scan_run_datetime
        ON scan_run(scan_datetime DESC);
        CREATE INDEX IF NOT EXISTS idx_scan_run_result_datetime
        ON scan_run_result(scan_datetime DESC, rank_no);
        """
    )
