from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone


DELISTING_EVENTS = {"DELISTING_NOTICE", "DELISTING_OR_TRANSFER"}


@dataclass(frozen=True)
class ScanThresholds:
    max_price: float | None = None


@dataclass(frozen=True)
class ScanTargetUpdate:
    added: tuple[str, ...]
    retained: tuple[str, ...]
    removed: tuple[str, ...]


def _has_unresolved_delisting_event(conn: sqlite3.Connection, stock_id: int, as_of: str) -> bool:
    row = conn.execute(
        """
        SELECT event_type
        FROM corporate_event
        WHERE stock_id=?
          AND date(available_time) <= date(?)
          AND event_type IN ('DELISTING_NOTICE', 'DELISTING_OR_TRANSFER', 'COMPLIANCE_REGAINED')
        ORDER BY datetime(available_time) DESC, event_id DESC
        LIMIT 1
        """,
        (stock_id, as_of),
    ).fetchone()
    return bool(row and row["event_type"] in DELISTING_EVENTS)


def update_scan_targets(
    conn: sqlite3.Connection,
    as_of: str,
    thresholds: ScanThresholds,
    scan_datetime: str | None = None,
) -> ScanTargetUpdate:
    scan_datetime = scan_datetime or datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )
    previous = {
        row["stock_id"]: row["ticker"]
        for row in conn.execute(
            """
            SELECT st.stock_id, sm.ticker
            FROM scan_target st JOIN stock_master sm ON sm.stock_id=st.stock_id
            """
        )
    }
    rows = conn.execute(
        """
        WITH latest_market_date AS (
            SELECT stock_id, MAX(trade_date) AS trade_date
            FROM stock_daily
            WHERE trade_date <= ? AND is_final=1
            GROUP BY stock_id
        ),
        latest_snapshot AS (
            SELECT stock_id, MAX(snapshot_time) AS snapshot_time
            FROM market_snapshot
            WHERE datetime(snapshot_time) <= datetime(?)
            GROUP BY stock_id
        )
        SELECT sm.stock_id, sm.ticker, sm.market_cap_usd, sm.is_active,
               sm.delisted_date,
               COALESCE(ms.quote_date, sd.trade_date) AS trade_date,
               COALESCE(ms.price, sd.adjusted_close, sd.close) AS close,
               COALESCE(ms.dollar_volume, sd.dollar_volume, 0) AS dollar_volume
        FROM stock_master sm
        LEFT JOIN latest_market_date lm ON lm.stock_id=sm.stock_id
        LEFT JOIN stock_daily sd
          ON sd.stock_id=lm.stock_id AND sd.trade_date=lm.trade_date
        LEFT JOIN latest_snapshot ls ON ls.stock_id=sm.stock_id
        LEFT JOIN market_snapshot ms
          ON ms.stock_id=ls.stock_id AND ms.snapshot_time=ls.snapshot_time
        ORDER BY sm.ticker
        """,
        (as_of, scan_datetime),
    ).fetchall()

    qualified: dict[int, sqlite3.Row] = {}
    safe_existing_ids: set[int] = set()
    exclusion_reasons: dict[int, str] = {}
    for row in rows:
        if not row["is_active"]:
            exclusion_reasons[row["stock_id"]] = "非アクティブ銘柄"
            continue
        if row["delisted_date"] and row["delisted_date"] <= as_of:
            exclusion_reasons[row["stock_id"]] = "退場日到来"
            continue
        if not row["trade_date"]:
            exclusion_reasons[row["stock_id"]] = "市場データ長期途絶"
            continue
        if _has_unresolved_delisting_event(conn, row["stock_id"], as_of):
            exclusion_reasons[row["stock_id"]] = "未解消の上場廃止警告"
            continue
        price = float(row["close"] or 0)
        if thresholds.max_price is not None and price > thresholds.max_price:
            exclusion_reasons[row["stock_id"]] = "最高株価の範囲外"
            continue
        if row["stock_id"] in previous:
            safe_existing_ids.add(row["stock_id"])
        qualified[row["stock_id"]] = row

    for stock_id, row in qualified.items():
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date, reference_trade_date,
                reference_price, reference_dollar_volume, scan_datetime
            ) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(stock_id) DO UPDATE SET
                last_qualified_date=excluded.last_qualified_date,
                reference_trade_date=excluded.reference_trade_date,
                reference_price=excluded.reference_price,
                reference_dollar_volume=excluded.reference_dollar_volume,
                scan_datetime=excluded.scan_datetime,
                updated_at=CURRENT_TIMESTAMP
            """,
            (
                stock_id,
                as_of,
                as_of,
                row["trade_date"],
                float(row["close"]),
                float(row["dollar_volume"] or 0),
                scan_datetime,
            ),
        )

    if safe_existing_ids:
        conn.executemany(
            """
            UPDATE scan_target
            SET scan_datetime=?, updated_at=CURRENT_TIMESTAMP
            WHERE stock_id=?
            """,
            [(scan_datetime, stock_id) for stock_id in safe_existing_ids],
        )

    # Rebuild membership from the sole user threshold on every scan.
    removed_ids = set(previous) - safe_existing_ids
    if removed_ids:
        conn.executemany(
            """
            INSERT INTO scan_target_change(
                stock_id, change_date, change_type, reason, scan_datetime
            ) VALUES(?, ?, 'REMOVED', ?, ?)
            ON CONFLICT(stock_id, change_date, change_type) DO UPDATE SET
                reason=excluded.reason,
                scan_datetime=excluded.scan_datetime,
                created_at=CURRENT_TIMESTAMP
            """,
            [
                (stock_id, as_of, exclusion_reasons[stock_id], scan_datetime)
                for stock_id in removed_ids
            ],
        )
        conn.executemany(
            "DELETE FROM scan_target WHERE stock_id=?",
            [(stock_id,) for stock_id in removed_ids],
        )

    added_ids = set(qualified) - set(previous)
    if added_ids:
        conn.executemany(
            """
            INSERT INTO scan_target_change(
                stock_id, change_date, change_type, reason, scan_datetime
            ) VALUES(?, ?, 'ADDED', 'スキャン閾値を充足', ?)
            ON CONFLICT(stock_id, change_date, change_type) DO UPDATE SET
                reason=excluded.reason,
                scan_datetime=excluded.scan_datetime,
                created_at=CURRENT_TIMESTAMP
            """,
            [(stock_id, as_of, scan_datetime) for stock_id in added_ids],
        )
    retained_ids = safe_existing_ids
    tickers = {row["stock_id"]: row["ticker"] for row in rows}
    return ScanTargetUpdate(
        added=tuple(sorted(tickers[i] for i in added_ids)),
        retained=tuple(sorted(tickers[i] for i in retained_ids)),
        removed=tuple(sorted(previous[i] for i in removed_ids)),
    )
