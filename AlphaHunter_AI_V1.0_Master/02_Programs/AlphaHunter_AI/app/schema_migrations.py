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
