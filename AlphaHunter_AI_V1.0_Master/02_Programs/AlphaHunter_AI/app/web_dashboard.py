from __future__ import annotations

from datetime import date, datetime, timezone
import math
import sqlite3

from app.config import settings
from app.moomoo_universe import sync_us_universe
from app.scan_targets import ScanThresholds, update_scan_targets
from app.schema_migrations import apply_schema_migrations


def _number(value: object, default: float = 0.0) -> float:
    return float(value) if value is not None else default


def default_thresholds() -> ScanThresholds:
    return ScanThresholds(max_price=settings.scan_max_price)


def validate_thresholds(values: dict) -> ScanThresholds:
    def numeric(name: str, default: float) -> float:
        raw = values.get(name, default)
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be numeric") from exc
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be a non-negative finite number")
        return value

    defaults = default_thresholds()
    raw_max = values.get("max_price", defaults.max_price)
    max_price = None if raw_max in {None, ""} else numeric("max_price", 0)
    return ScanThresholds(max_price=max_price)


def _threshold_dict(thresholds: ScanThresholds) -> dict:
    return {"max_price": thresholds.max_price}


def _scan_history(conn: sqlite3.Connection) -> list[dict]:
    return [
        {
            "run_id": row["run_id"],
            "scan_date": row["scan_date"],
            "scan_datetime": row["scan_datetime"],
            "completed_at": row["completed_at"],
            "target_count": row["target_count"],
            "added_count": row["added_count"],
            "removed_count": row["removed_count"],
        }
        for row in conn.execute(
            """
            SELECT run_id, scan_date, scan_datetime, completed_at, target_count,
                   added_count, removed_count
            FROM scan_run
            WHERE status='COMPLETED'
            ORDER BY scan_datetime DESC, run_id DESC
            LIMIT 100
            """
        )
    ]


def _live_results(conn: sqlite3.Connection, as_of: str) -> list[dict]:
    rows = conn.execute(
        """
        WITH latest_score_date AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily WHERE score_date <= ? GROUP BY stock_id
        ),
        latest_market_date AS (
            SELECT stock_id, MAX(trade_date) AS trade_date
            FROM stock_daily WHERE trade_date <= ? GROUP BY stock_id
        ),
        latest_warning AS (
            SELECT ce.stock_id, ce.event_type
            FROM corporate_event ce
            JOIN (
                SELECT stock_id, MAX(available_time) AS available_time
                FROM corporate_event
                WHERE date(available_time) <= date(?)
                  AND event_type IN (
                    'DELISTING_NOTICE', 'DELISTING_OR_TRANSFER',
                    'COMPLIANCE_REGAINED'
                  )
                GROUP BY stock_id
            ) x ON x.stock_id=ce.stock_id AND x.available_time=ce.available_time
        )
        SELECT st.stock_id, st.added_date, st.last_qualified_date,
               st.scan_datetime,
               st.reference_trade_date, st.reference_price,
               st.reference_dollar_volume,
               sm.ticker, sm.company_name, sm.exchange, sm.is_active,
               sm.delisted_date,
               sd.score_date, sd.alpha_score, sd.risk_score, sd.net_score,
               sd.rating, sd.explanation,
               md.trade_date AS market_date, md.close, md.dollar_volume,
               lw.event_type AS latest_warning
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        LEFT JOIN latest_score_date ls ON ls.stock_id=st.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        LEFT JOIN latest_market_date lm ON lm.stock_id=st.stock_id
        LEFT JOIN stock_daily md
          ON md.stock_id=lm.stock_id AND md.trade_date=lm.trade_date
        LEFT JOIN latest_warning lw ON lw.stock_id=st.stock_id
        ORDER BY COALESCE(sd.net_score, -1) DESC, sm.ticker
        LIMIT ?
        """,
        (as_of, as_of, as_of, settings.top_n),
    ).fetchall()
    results = []
    for index, row in enumerate(rows, start=1):
        warning = row["latest_warning"] or ""
        results.append(
            {
                "rank": index,
                "scan_datetime": row["scan_datetime"],
                "stock_id": row["stock_id"],
                "ticker": row["ticker"],
                "company_name": row["company_name"] or row["ticker"],
                "exchange": row["exchange"] or "-",
                "price": _number(row["close"], _number(row["reference_price"])),
                "alpha": _number(row["alpha_score"]),
                "risk": _number(row["risk_score"]),
                "net": _number(row["net_score"]),
                "dollar_volume": _number(
                    row["dollar_volume"],
                    _number(row["reference_dollar_volume"]),
                ),
                "rating": row["rating"] or "PENDING",
                "status": "新規" if row["added_date"] == as_of else "継続",
                "added_date": row["added_date"],
                "last_qualified_date": row["last_qualified_date"],
                "score_date": row["score_date"],
                "market_date": row["market_date"] or row["reference_trade_date"],
                "explanation": row["explanation"] or "評価データ待ち",
                "checks": {
                    "listed": bool(row["is_active"]) and not (
                        row["delisted_date"] and row["delisted_date"] <= as_of
                    ),
                    "warning_free": warning not in {
                        "DELISTING_NOTICE",
                        "DELISTING_OR_TRANSFER",
                    },
                    "data_current": bool(row["market_date"]),
                },
            }
        )
    return results


def _snapshot_payload(
    conn: sqlite3.Connection,
    run: sqlite3.Row,
    histories: list[dict],
) -> dict:
    results = [
        {
            "rank": row["rank_no"],
            "scan_datetime": row["scan_datetime"],
            "stock_id": row["stock_id"],
            "ticker": row["ticker"],
            "company_name": row["company_name"],
            "exchange": row["exchange"],
            "price": row["price"],
            "alpha": row["alpha_score"],
            "risk": row["risk_score"],
            "net": row["net_score"],
            "dollar_volume": row["dollar_volume"],
            "rating": row["rating"],
            "status": row["target_status"],
            "added_date": row["added_date"],
            "last_qualified_date": row["last_qualified_date"],
            "score_date": row["score_date"],
            "market_date": row["market_date"],
            "explanation": row["explanation"],
            "checks": {
                "listed": bool(row["is_listed"]),
                "warning_free": bool(row["warning_free"]),
                "data_current": bool(row["data_current"]),
            },
        }
        for row in conn.execute(
            "SELECT * FROM scan_run_result WHERE run_id=? ORDER BY rank_no",
            (run["run_id"],),
        )
    ]
    return {
        "run_id": run["run_id"],
        "as_of": run["scan_date"],
        "scan_datetime": run["scan_datetime"],
        "updated_at": run["scan_datetime"],
        "summary": {
            "targets": run["target_count"],
            "added": run["added_count"],
            "removed": run["removed_count"],
            "evaluated": run["evaluated_count"],
        },
        "thresholds": {"max_price": run["max_price"]},
        "results": results,
        "history": histories,
        "is_historical": bool(histories and run["run_id"] != histories[0]["run_id"]),
    }


def dashboard_payload(
    conn: sqlite3.Connection,
    as_of: str | None = None,
    run_id: int | None = None,
) -> dict:
    as_of = as_of or date.today().isoformat()
    apply_schema_migrations(conn)
    histories = _scan_history(conn)
    if run_id is not None:
        run = conn.execute(
            "SELECT * FROM scan_run WHERE run_id=? AND status='COMPLETED'",
            (run_id,),
        ).fetchone()
        if not run:
            raise ValueError("scan run was not found")
        return _snapshot_payload(conn, run, histories)
    if histories:
        run = conn.execute(
            "SELECT * FROM scan_run WHERE run_id=?",
            (histories[0]["run_id"],),
        ).fetchone()
        return _snapshot_payload(conn, run, histories)

    results = _live_results(conn, as_of)
    changes = {
        row["change_type"]: row["count"]
        for row in conn.execute(
            """
            SELECT change_type, COUNT(*) AS count FROM scan_target_change
            WHERE change_date=? GROUP BY change_type
            """,
            (as_of,),
        )
    }
    return {
        "run_id": None,
        "as_of": as_of,
        "scan_datetime": f"{as_of}T07:30:00+00:00",
        "updated_at": f"{as_of}T07:30:00+00:00",
        "summary": {
            "targets": len(results),
            "added": int(changes.get("ADDED", 0)),
            "removed": int(changes.get("REMOVED", 0)),
            "evaluated": sum(1 for row in results if row["score_date"]),
        },
        "thresholds": _threshold_dict(default_thresholds()),
        "results": results,
        "history": [],
        "is_historical": False,
    }


def run_scan(
    conn: sqlite3.Connection,
    thresholds: ScanThresholds,
    as_of: str | None = None,
    refresh_market: bool = False,
) -> dict:
    as_of = as_of or date.today().isoformat()
    apply_schema_migrations(conn)
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if refresh_market:
        sync_us_universe(conn, thresholds.max_price, as_of)
    update = update_scan_targets(
        conn,
        as_of,
        thresholds,
        scan_datetime=started_at,
    )
    results = _live_results(conn, as_of)
    target_count = conn.execute("SELECT COUNT(*) FROM scan_target").fetchone()[0]
    evaluated_count = conn.execute(
        """
        SELECT COUNT(*) FROM scan_target st
        WHERE EXISTS (
            SELECT 1 FROM score_daily sd
            WHERE sd.stock_id=st.stock_id AND sd.score_date <= ?
        )
        """,
        (as_of,),
    ).fetchone()[0]
    completed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cursor = conn.execute(
        """
        INSERT INTO scan_run(
            scan_date, scan_datetime, started_at, completed_at,
            min_price, max_price,
            min_dollar_volume, min_market_cap, max_market_age_days,
            target_count, added_count, removed_count, evaluated_count, status
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'COMPLETED')
        """,
        (
            as_of,
            started_at,
            started_at,
            completed_at,
            0.0,
            thresholds.max_price,
            0.0,
            0.0,
            0,
            target_count,
            len(update.added),
            len(update.removed),
            evaluated_count,
        ),
    )
    run_id = cursor.lastrowid
    conn.executemany(
        """
        INSERT INTO scan_run_result(
            run_id, stock_id, rank_no, scan_datetime,
            ticker, company_name, exchange,
            price, alpha_score, risk_score, net_score, dollar_volume,
            rating, target_status, added_date, last_qualified_date,
            score_date, market_date, explanation, is_listed,
            warning_free, data_current
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            (
                run_id,
                row["stock_id"],
                row["rank"],
                started_at,
                row["ticker"],
                row["company_name"],
                row["exchange"],
                row["price"],
                row["alpha"],
                row["risk"],
                row["net"],
                row["dollar_volume"],
                row["rating"],
                row["status"],
                row["added_date"],
                row["last_qualified_date"],
                row["score_date"],
                row["market_date"],
                row["explanation"],
                int(row["checks"]["listed"]),
                int(row["checks"]["warning_free"]),
                int(row["checks"]["data_current"]),
            )
            for row in results
        ],
    )
    return {
        "run_id": run_id,
        "as_of": as_of,
        "scan_datetime": started_at,
        "updated_at": completed_at,
        "added": list(update.added),
        "retained": list(update.retained),
        "removed": list(update.removed),
    }
