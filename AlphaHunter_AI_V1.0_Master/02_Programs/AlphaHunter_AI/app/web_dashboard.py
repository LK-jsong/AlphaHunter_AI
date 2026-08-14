from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import math
import sqlite3
import threading
import time
from typing import Callable

from app.config import settings
from app.extreme_move import generate_extreme_move_alerts
from app.market_data import (
    MarketDataError,
    MoomooOpenDProvider,
    OperationCancelled,
    YahooFinanceProvider,
)
from app.moomoo_universe import sync_us_universe
from app.news_intelligence import (
    NewsSyncResult,
    information_source_status,
    sync_candidate_news,
)
from app.opend_process import ensure_opend_running
from app.scan_targets import ScanTargetUpdate, ScanThresholds, update_scan_targets
from app.score_engine import recalculate_stock_score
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
    max_price = (
        defaults.max_price
        if raw_max in {None, ""}
        else numeric("max_price", 0)
    )
    return ScanThresholds(max_price=max_price)


def _threshold_dict(thresholds: ScanThresholds) -> dict:
    return {"max_price": thresholds.max_price}


class MarketRefreshDecisionRequired(MarketDataError):
    def __init__(self, message: str, metadata: dict):
        super().__init__(message)
        self.metadata = metadata


def stored_market_freshness(
    conn: sqlite3.Connection, as_of: str | None = None
) -> dict:
    as_of_date = date.fromisoformat(as_of or date.today().isoformat())
    row = conn.execute(
        """
        SELECT MAX(market_date) FROM (
            SELECT MAX(ms.quote_date) AS market_date
            FROM market_snapshot ms JOIN scan_target st ON st.stock_id=ms.stock_id
            WHERE date(ms.quote_date) <= date(?)
            UNION ALL
            SELECT MAX(sd.trade_date) AS market_date
            FROM stock_daily sd JOIN scan_target st ON st.stock_id=sd.stock_id
            WHERE sd.is_final=1 AND date(sd.trade_date) <= date(?)
        )
        """,
        (as_of_date.isoformat(), as_of_date.isoformat()),
    ).fetchone()
    latest = date.fromisoformat(row[0]) if row and row[0] else None
    age = None
    if latest:
        cursor = latest
        age = 0
        while cursor < as_of_date:
            cursor += timedelta(days=1)
            if cursor.weekday() < 5:
                age += 1
    usable = age is not None and age <= settings.stored_market_max_age_days
    return {
        "latest_market_date": latest.isoformat() if latest else None,
        "business_days_old": age,
        "fresh": age is not None and age <= settings.stored_market_fresh_days,
        "usable": usable,
        "max_age_days": settings.stored_market_max_age_days,
    }


def refresh_scan_targets_from_yahoo(
    conn: sqlite3.Connection,
    as_of: str,
    snapshot_time: str,
    cancel_check: Callable[[], bool] | None = None,
) -> dict:
    provider = YahooFinanceProvider()
    rows = conn.execute(
        """SELECT sm.stock_id,sm.ticker FROM scan_target st
           JOIN stock_master sm ON sm.stock_id=st.stock_id
           ORDER BY COALESCE((SELECT MAX(net_score) FROM score_daily sd
                              WHERE sd.stock_id=sm.stock_id),-1) DESC,sm.ticker
           LIMIT ?""",
        (settings.yahoo_fallback_target_limit,),
    ).fetchall()
    updated = 0
    errors: list[str] = []
    for stock in rows:
        if cancel_check and cancel_check():
            raise OperationCancelled("Scan cancelled by user.")
        try:
            frame = provider.history(str(stock["ticker"]), "14d")
            frame = frame[frame["date"] <= as_of].tail(2)
            if frame.empty:
                raise MarketDataError("no price at or before scan date")
            latest = frame.iloc[-1]
            previous = frame.iloc[-2] if len(frame) > 1 else None
            close = float(latest["close"])
            volume = float(latest["volume"])
            conn.execute(
                """
                INSERT INTO market_snapshot(
                    stock_id,snapshot_time,quote_date,price,previous_close,
                    open,high,low,volume,dollar_volume,volume_ratio,data_source
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(stock_id,snapshot_time) DO UPDATE SET
                    quote_date=excluded.quote_date,price=excluded.price,
                    previous_close=excluded.previous_close,open=excluded.open,
                    high=excluded.high,low=excluded.low,volume=excluded.volume,
                    dollar_volume=excluded.dollar_volume,data_source=excluded.data_source
                """,
                (
                    stock["stock_id"], snapshot_time, str(latest["date"]), close,
                    float(previous["close"]) if previous is not None else None,
                    float(latest["open"]), float(latest["high"]), float(latest["low"]),
                    volume, close * volume, 0.0, "yahoo-fallback",
                ),
            )
            updated += 1
        except (MarketDataError, OSError, ValueError, KeyError) as exc:
            errors.append(f"{stock['ticker']}: {exc}")
    if not updated:
        raise MarketDataError(
            "Yahoo fallback could not update any current scan target. "
            + (errors[0] if errors else "No scan targets are available.")
        )
    return {"requested": len(rows), "updated": updated, "failed": len(errors), "errors": errors[:10]}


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
            "status": row["status"],
        }
        for row in conn.execute(
            """
            SELECT run_id, scan_date, scan_datetime, completed_at, target_count,
                   added_count, removed_count, status
            FROM scan_run
            WHERE status IN ('COMPLETED','PARTIAL')
            ORDER BY scan_datetime DESC, run_id DESC
            LIMIT 100
            """
        )
    ]


def _live_results(
    conn: sqlite3.Connection,
    as_of: str,
    as_of_time: str | None = None,
) -> list[dict]:
    snapshot_cutoff = as_of_time or f"{as_of}T23:59:59+00:00"
    rows = conn.execute(
        """
        WITH latest_score_date AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily WHERE score_date <= ? GROUP BY stock_id
        ),
        ranked_market AS (
            SELECT stock_id, trade_date,
                   COALESCE(adjusted_close, close) AS close, dollar_volume,
                   LAG(COALESCE(adjusted_close, close)) OVER (
                       PARTITION BY stock_id ORDER BY trade_date
                   ) AS previous_close,
                   ROW_NUMBER() OVER (
                       PARTITION BY stock_id ORDER BY trade_date DESC
                   ) AS row_no
            FROM stock_daily
            WHERE trade_date <= ?
              AND COALESCE(adjusted_close, close) IS NOT NULL
              AND is_final=1
        ),
        latest_snapshot AS (
            SELECT stock_id, MAX(snapshot_time) AS snapshot_time
            FROM market_snapshot
            WHERE datetime(snapshot_time) <= datetime(?)
            GROUP BY stock_id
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
               sm.ticker, sm.company_name, sm.exchange,
               COALESCE(
                   NULLIF(sm.industry, ''), NULLIF(sm.sector, ''), '未分類'
               ) AS industry,
               sm.is_active,
               sm.delisted_date,
               sd.score_date, sd.alpha_score, sd.risk_score, sd.net_score,
               sd.rating, sd.explanation,
               COALESCE(ms.quote_date, md.trade_date) AS market_date,
               COALESCE(ms.price, md.close) AS close,
               COALESCE(ms.previous_close, md.previous_close) AS previous_close,
               COALESCE(ms.dollar_volume, md.dollar_volume) AS dollar_volume,
               ema.risk_score AS extreme_move_risk_score,
               ema.risk_level AS extreme_move_risk_level,
               ema.upside_score, ema.direction_label,
               ema.predicted_for_date, ema.factors_json,
               lw.event_type AS latest_warning
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        LEFT JOIN latest_score_date ls ON ls.stock_id=st.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        LEFT JOIN ranked_market md
          ON md.stock_id=st.stock_id AND md.row_no=1
        LEFT JOIN latest_snapshot lms ON lms.stock_id=st.stock_id
        LEFT JOIN market_snapshot ms
          ON ms.stock_id=lms.stock_id AND ms.snapshot_time=lms.snapshot_time
        LEFT JOIN extreme_move_alert ema
          ON ema.stock_id=st.stock_id AND ema.alert_date=?
        LEFT JOIN latest_warning lw ON lw.stock_id=st.stock_id
        ORDER BY COALESCE(sd.net_score, -1) DESC, sm.ticker
        LIMIT ?
        """,
        (as_of, as_of, snapshot_cutoff, as_of, as_of, settings.top_n),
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
                "industry": row["industry"],
                "price": _number(row["close"], _number(row["reference_price"])),
                "previous_close": (
                    float(row["previous_close"])
                    if row["previous_close"] is not None else None
                ),
                "price_change": (
                    _number(row["close"]) - _number(row["previous_close"])
                    if row["close"] is not None and row["previous_close"] is not None
                    else None
                ),
                "price_change_pct": (
                    (_number(row["close"]) - _number(row["previous_close"]))
                    / _number(row["previous_close"]) * 100
                    if row["close"] is not None
                    and row["previous_close"] not in (None, 0)
                    else None
                ),
                "alpha": _number(row["alpha_score"]),
                "risk": _number(row["risk_score"]),
                "net": _number(row["net_score"]),
                "extreme_move_risk_score": row["extreme_move_risk_score"],
                "extreme_move_risk_level": (
                    row["extreme_move_risk_level"] or "NORMAL"
                ),
                "upside_score": row["upside_score"],
                "direction_label": row["direction_label"] or "NEUTRAL",
                "predicted_for_date": row["predicted_for_date"],
                "extreme_move_factors": json.loads(row["factors_json"] or "[]"),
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
            "industry": row["industry"],
            "price": row["price"],
            "previous_close": row["previous_close"],
            "price_change": row["price_change"],
            "price_change_pct": row["price_change_pct"],
            "extreme_move_risk_score": row["extreme_move_risk_score"],
            "extreme_move_risk_level": row["extreme_move_risk_level"] or "NORMAL",
            "upside_score": row["upside_score"],
            "direction_label": row["direction_label"] or "NEUTRAL",
            "predicted_for_date": row["predicted_for_date"],
            "extreme_move_factors": json.loads(
                row["extreme_move_factors_json"] or "[]"
            ),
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
        "configured_thresholds": _threshold_dict(default_thresholds()),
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
    conn.commit()
    histories = _scan_history(conn)
    if run_id is not None:
        run = conn.execute(
            "SELECT * FROM scan_run WHERE run_id=? AND status IN ('COMPLETED','PARTIAL')",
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
        "configured_thresholds": _threshold_dict(default_thresholds()),
        "results": results,
        "history": [],
        "is_historical": False,
    }


def scan_targets_payload(
    conn: sqlite3.Connection,
    *,
    page: int = 1,
    page_size: int = 50,
    search: str = "",
    status: str = "ALL",
    sort: str = "net",
    direction: str = "desc",
) -> dict:
    """Return the current scan target list with server-side filtering and paging."""
    apply_schema_migrations(conn)
    if page < 1:
        raise ValueError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100")
    if status not in {"ALL", "NEW", "CONTINUING"}:
        raise ValueError("status must be ALL, NEW, or CONTINUING")
    if direction not in {"asc", "desc"}:
        raise ValueError("direction must be asc or desc")

    sort_columns = {
        "ticker": "sm.ticker COLLATE NOCASE",
        "company_name": "COALESCE(sm.company_name, sm.ticker) COLLATE NOCASE",
        "industry": "COALESCE(sm.industry, sm.sector, '') COLLATE NOCASE",
        "price": "COALESCE(ms.price, md.close, st.reference_price, 0)",
        "price_change": (
            "COALESCE(ms.price, md.close, st.reference_price, 0) - "
            "COALESCE(ms.previous_close, md.previous_close, 0)"
        ),
        "price_change_pct": (
            "CASE WHEN COALESCE(ms.previous_close, md.previous_close, 0) <> 0 "
            "THEN (COALESCE(ms.price, md.close, st.reference_price, 0) - "
            "COALESCE(ms.previous_close, md.previous_close)) / "
            "COALESCE(ms.previous_close, md.previous_close) * 100.0 "
            "ELSE 0 END"
        ),
        "dollar_volume": (
            "COALESCE(ms.dollar_volume, md.dollar_volume, "
            "st.reference_dollar_volume, 0)"
        ),
        "extreme_move_risk": "COALESCE(ema.risk_score, 0)",
        "net": "COALESCE(sd.net_score, -1)",
        "rating": "COALESCE(sd.rating, 'PENDING')",
        "added_date": "st.added_date",
        "last_qualified_date": "st.last_qualified_date",
    }
    if sort not in sort_columns:
        raise ValueError("unsupported sort column")
    if sort == "net":
        if direction == "desc":
            order_clause = (
                "COALESCE(sd.net_score, -1) DESC, "
                "COALESCE(ms.price, md.close, st.reference_price, 0) ASC, "
                "sm.ticker COLLATE NOCASE ASC"
            )
        else:
            order_clause = (
                "COALESCE(sd.net_score, -1) ASC, "
                "sm.ticker COLLATE NOCASE ASC"
            )
    else:
        order_clause = (
            f"{sort_columns[sort]} {direction.upper()}, "
            "COALESCE(sd.net_score, -1) DESC, "
            "sm.ticker COLLATE NOCASE ASC"
        )

    latest_run = conn.execute(
        """
        SELECT scan_date, scan_datetime
        FROM scan_run
        WHERE status='COMPLETED'
        ORDER BY scan_datetime DESC, run_id DESC
        LIMIT 1
        """
    ).fetchone()
    as_of = (
        latest_run["scan_date"]
        if latest_run
        else conn.execute(
            "SELECT COALESCE(MAX(last_qualified_date), ? ) FROM scan_target",
            (date.today().isoformat(),),
        ).fetchone()[0]
    )
    updated_at = latest_run["scan_datetime"] if latest_run else None

    conditions: list[str] = []
    parameters: list[object] = []
    normalized_search = search.strip()
    if normalized_search:
        conditions.append(
            "(UPPER(sm.ticker) LIKE UPPER(?) "
            "OR UPPER(COALESCE(sm.company_name, '')) LIKE UPPER(?) "
            "OR UPPER(COALESCE(sm.industry, sm.sector, '')) LIKE UPPER(?))"
        )
        pattern = f"%{normalized_search}%"
        parameters.extend((pattern, pattern, pattern))
    if status == "NEW":
        conditions.append("st.added_date = ?")
        parameters.append(as_of)
    elif status == "CONTINUING":
        conditions.append("st.added_date <> ?")
        parameters.append(as_of)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    total = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        {where_clause}
        """,
        parameters,
    ).fetchone()[0]
    summary_row = conn.execute(
        """
        SELECT COUNT(*) AS targets,
               SUM(CASE WHEN st.added_date=? THEN 1 ELSE 0 END) AS new_targets,
               SUM(CASE WHEN sd.stock_id IS NOT NULL THEN 1 ELSE 0 END) AS evaluated
        FROM scan_target st
        LEFT JOIN (
            SELECT stock_id FROM score_daily GROUP BY stock_id
        ) sd ON sd.stock_id=st.stock_id
        """,
        (as_of,),
    ).fetchone()

    offset = (page - 1) * page_size
    rows = conn.execute(
        f"""
        WITH latest_score AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily GROUP BY stock_id
        ),
        ranked_market AS (
            SELECT stock_id, trade_date,
                   COALESCE(adjusted_close, close) AS close, dollar_volume,
                   LAG(COALESCE(adjusted_close, close)) OVER (
                       PARTITION BY stock_id ORDER BY trade_date
                   ) AS previous_close,
                   ROW_NUMBER() OVER (
                       PARTITION BY stock_id ORDER BY trade_date DESC
                   ) AS row_no
            FROM stock_daily
            WHERE COALESCE(adjusted_close, close) IS NOT NULL AND is_final=1
        ),
        latest_snapshot AS (
            SELECT stock_id, MAX(snapshot_time) AS snapshot_time
            FROM market_snapshot
            WHERE (? IS NULL OR datetime(snapshot_time) <= datetime(?))
            GROUP BY stock_id
        )
        SELECT st.stock_id, st.added_date, st.last_qualified_date,
               st.scan_datetime, st.reference_trade_date,
               st.reference_price, st.reference_dollar_volume,
               sm.ticker, COALESCE(sm.company_name, sm.ticker) AS company_name,
               COALESCE(sm.exchange, '-') AS exchange,
               COALESCE(
                   NULLIF(sm.industry, ''), NULLIF(sm.sector, ''), '未分類'
               ) AS industry,
               COALESCE(ms.quote_date, md.trade_date) AS market_date,
               COALESCE(ms.price, md.close) AS close,
               COALESCE(ms.previous_close, md.previous_close) AS previous_close,
               COALESCE(ms.dollar_volume, md.dollar_volume) AS dollar_volume,
               sd.score_date, sd.alpha_score, sd.risk_score, sd.net_score,
               COALESCE(sd.rating, 'PENDING') AS rating,
               ema.risk_score AS extreme_move_risk_score,
               ema.risk_level AS extreme_move_risk_level,
               ema.upside_score, ema.direction_label,
               ema.predicted_for_date, ema.factors_json
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        LEFT JOIN latest_score ls ON ls.stock_id=st.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        LEFT JOIN ranked_market md
          ON md.stock_id=st.stock_id AND md.row_no=1
        LEFT JOIN latest_snapshot lms ON lms.stock_id=st.stock_id
        LEFT JOIN market_snapshot ms
          ON ms.stock_id=lms.stock_id AND ms.snapshot_time=lms.snapshot_time
        LEFT JOIN extreme_move_alert ema
          ON ema.stock_id=st.stock_id AND ema.alert_date=?
        {where_clause}
        ORDER BY {order_clause}
        LIMIT ? OFFSET ?
        """,
        [updated_at, updated_at, as_of, *parameters, page_size, offset],
    ).fetchall()

    return {
        "as_of": as_of,
        "updated_at": updated_at,
        "summary": {
            "targets": summary_row["targets"],
            "new": summary_row["new_targets"] or 0,
            "continuing": summary_row["targets"] - (summary_row["new_targets"] or 0),
            "evaluated": summary_row["evaluated"] or 0,
        },
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, math.ceil(total / page_size)),
        },
        "filters": {
            "search": normalized_search,
            "status": status,
            "sort": sort,
            "direction": direction,
        },
        "targets": [
            {
                "stock_id": row["stock_id"],
                "ticker": row["ticker"],
                "company_name": row["company_name"],
                "exchange": row["exchange"],
                "industry": row["industry"],
                "price": _number(row["close"], _number(row["reference_price"])),
                "previous_close": (
                    float(row["previous_close"])
                    if row["previous_close"] is not None else None
                ),
                "price_change": (
                    _number(row["close"]) - _number(row["previous_close"])
                    if row["close"] is not None and row["previous_close"] is not None
                    else None
                ),
                "price_change_pct": (
                    (_number(row["close"]) - _number(row["previous_close"]))
                    / _number(row["previous_close"]) * 100
                    if row["close"] is not None
                    and row["previous_close"] not in (None, 0)
                    else None
                ),
                "dollar_volume": _number(
                    row["dollar_volume"], _number(row["reference_dollar_volume"])
                ),
                "market_date": row["market_date"] or row["reference_trade_date"],
                "alpha": row["alpha_score"],
                "risk": row["risk_score"],
                "net": row["net_score"],
                "rating": row["rating"],
                "extreme_move_risk_score": row["extreme_move_risk_score"],
                "extreme_move_risk_level": row["extreme_move_risk_level"] or "NORMAL",
                "upside_score": row["upside_score"],
                "direction_label": row["direction_label"] or "NEUTRAL",
                "predicted_for_date": row["predicted_for_date"],
                "extreme_move_factors": (
                    json.loads(row["factors_json"] or "[]")
                ),
                "score_date": row["score_date"],
                "status": "NEW" if row["added_date"] == as_of else "CONTINUING",
                "added_date": row["added_date"],
                "last_qualified_date": row["last_qualified_date"],
                "scan_datetime": row["scan_datetime"],
            }
            for row in rows
        ],
    }


def signals_payload(
    conn: sqlite3.Connection,
    *,
    page: int = 1,
    page_size: int = 50,
    search: str = "",
    signal_type: str = "ALL",
    status: str = "ALL",
    source: str = "ALL",
    sort: str = "signal_time",
    direction: str = "desc",
) -> dict:
    """Return history and trade signals as one paged list."""
    apply_schema_migrations(conn)
    if page < 1:
        raise ValueError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100")
    if source not in {"ALL", "HISTORY", "TRADE"}:
        raise ValueError("source must be ALL, HISTORY, or TRADE")
    if direction not in {"asc", "desc"}:
        raise ValueError("direction must be asc or desc")

    sort_columns = {
        "signal_time": "signal_time",
        "ticker": "ticker COLLATE NOCASE",
        "signal_type": "signal_type COLLATE NOCASE",
        "net": "COALESCE(net_score, -1)",
        "status": "status COLLATE NOCASE",
    }
    if sort not in sort_columns:
        raise ValueError("unsupported sort column")

    signals_cte = """
        WITH signals AS (
            SELECT 'HISTORY' AS source,
                   sh.signal_id, sh.stock_id, sh.signal_time, sh.trade_date,
                   sh.signal_type, sh.from_rating, sh.to_rating,
                   sh.score_date, sh.model_version,
                   sh.entry_reference_price, sh.status,
                   sm.ticker, COALESCE(sm.company_name, sm.ticker) AS company_name,
                   COALESCE(sm.exchange, '-') AS exchange,
                   sd.alpha_score, sd.risk_score, sd.net_score,
                   COALESCE(sd.explanation, '') AS reason
            FROM signal_history sh
            JOIN stock_master sm ON sm.stock_id=sh.stock_id
            LEFT JOIN score_daily sd
              ON sd.stock_id=sh.stock_id AND sd.score_date=sh.score_date

            UNION ALL

            SELECT 'TRADE' AS source,
                   ts.signal_id, ts.stock_id, ts.signal_time,
                   date(ts.signal_time) AS trade_date,
                   ts.signal_type, NULL AS from_rating,
                   COALESCE(sd.rating, REPLACE(ts.signal_type, 'SCAN_', '')) AS to_rating,
                   sd.score_date, sd.model_version,
                   md.close AS entry_reference_price, ts.status,
                   sm.ticker, COALESCE(sm.company_name, sm.ticker) AS company_name,
                   COALESCE(sm.exchange, '-') AS exchange,
                   COALESCE(ts.alpha_score, sd.alpha_score) AS alpha_score,
                   COALESCE(ts.risk_score, sd.risk_score) AS risk_score,
                   sd.net_score, COALESCE(ts.trigger_reason, '') AS reason
            FROM trade_signal ts
            JOIN stock_master sm ON sm.stock_id=ts.stock_id
            LEFT JOIN score_daily sd
              ON sd.stock_id=ts.stock_id
             AND sd.score_date=(
                SELECT MAX(x.score_date) FROM score_daily x
                WHERE x.stock_id=ts.stock_id
                  AND x.score_date <= date(ts.signal_time)
             )
            LEFT JOIN stock_daily md
              ON md.stock_id=ts.stock_id
             AND md.trade_date=(
                SELECT MAX(x.trade_date) FROM stock_daily x
                WHERE x.stock_id=ts.stock_id
                  AND x.trade_date <= date(ts.signal_time)
             )
        )
    """

    conditions: list[str] = []
    parameters: list[object] = []
    normalized_search = search.strip()
    if normalized_search:
        conditions.append(
            "(UPPER(ticker) LIKE UPPER(?) OR UPPER(company_name) LIKE UPPER(?))"
        )
        pattern = f"%{normalized_search}%"
        parameters.extend((pattern, pattern))
    if signal_type != "ALL":
        conditions.append("signal_type = ?")
        parameters.append(signal_type)
    if status != "ALL":
        conditions.append("status = ?")
        parameters.append(status)
    if source != "ALL":
        conditions.append("source = ?")
        parameters.append(source)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    total = conn.execute(
        f"{signals_cte} SELECT COUNT(*) FROM signals {where_clause}",
        parameters,
    ).fetchone()[0]
    summary = conn.execute(
        f"""
        {signals_cte}
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END) AS open_count,
               SUM(CASE WHEN signal_type IN (
                   'UPGRADE', 'NEW_TOP20', 'SCAN_FOCUS',
                   'SCAN_TRIAL', 'SCAN_CONFIRMED'
               ) THEN 1 ELSE 0 END) AS positive_count,
               SUM(CASE WHEN signal_type IN (
                   'DOWNGRADE', 'RISK_ALERT', 'SCAN_HIGH_RISK'
               ) THEN 1 ELSE 0 END) AS risk_count
        FROM signals
        """
    ).fetchone()
    types = [
        row[0]
        for row in conn.execute(
            f"{signals_cte} SELECT DISTINCT signal_type FROM signals ORDER BY signal_type"
        )
    ]
    offset = (page - 1) * page_size
    rows = conn.execute(
        f"""
        {signals_cte}
        SELECT * FROM signals
        {where_clause}
        ORDER BY {sort_columns[sort]} {direction.upper()},
                 signal_time DESC, ticker COLLATE NOCASE ASC, source ASC, signal_id DESC
        LIMIT ? OFFSET ?
        """,
        [*parameters, page_size, offset],
    ).fetchall()

    return {
        "summary": {
            "total": summary["total"],
            "open": summary["open_count"] or 0,
            "positive": summary["positive_count"] or 0,
            "risk": summary["risk_count"] or 0,
        },
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, math.ceil(total / page_size)),
        },
        "filters": {
            "search": normalized_search,
            "signal_type": signal_type,
            "status": status,
            "source": source,
            "sort": sort,
            "direction": direction,
        },
        "signal_types": types,
        "signals": [
            {
                "signal_key": f"{row['source']}-{row['signal_id']}",
                "source": row["source"],
                "signal_id": row["signal_id"],
                "stock_id": row["stock_id"],
                "signal_time": row["signal_time"],
                "trade_date": row["trade_date"],
                "signal_type": row["signal_type"],
                "from_rating": row["from_rating"],
                "to_rating": row["to_rating"],
                "score_date": row["score_date"],
                "model_version": row["model_version"],
                "entry_reference_price": row["entry_reference_price"],
                "status": row["status"],
                "ticker": row["ticker"],
                "company_name": row["company_name"],
                "exchange": row["exchange"],
                "alpha": row["alpha_score"],
                "risk": row["risk_score"],
                "net": row["net_score"],
                "reason": row["reason"],
            }
            for row in rows
        ],
    }


EVENT_LABELS = {
    "MAJOR_CONTRACT": "大型契約",
    "STRATEGIC_PARTNERSHIP": "戦略的提携",
    "CUSTOMER_EXPANSION": "顧客拡大",
    "CONTRACT_TERMINATION": "契約終了",
    "MERGER_ACQUISITION": "合併・買収",
    "SHARE_BUYBACK": "自社株買い",
    "REVERSE_SPLIT": "株式併合",
    "SPINOFF": "事業分離",
    "ATM_OFFERING": "ATM増資",
    "PUBLIC_OFFERING": "公募増資",
    "PRIVATE_PLACEMENT": "第三者割当",
    "DEBT_REFINANCING": "債務借換",
    "GOING_CONCERN": "継続企業警告",
    "FDA_APPROVAL": "FDA承認",
    "FDA_REJECTION": "FDA却下",
    "DELISTING_NOTICE": "上場廃止警告",
    "COMPLIANCE_REGAINED": "上場基準回復",
    "SEC_INVESTIGATION": "SEC調査",
    "EARNINGS_BEAT": "決算上振れ",
    "EARNINGS_MISS": "決算下振れ",
    "GUIDANCE_RAISED": "業績予想引上げ",
    "GUIDANCE_CUT": "業績予想引下げ",
    "CASH_FLOW_IMPROVEMENT": "キャッシュフロー改善",
    "INSIDER_BUY": "内部者買い",
    "INSIDER_SELL": "内部者売り",
    "CEO_CHANGE": "経営者交代",
    "PRODUCT_LAUNCH": "新製品",
    "CLINICAL_SUCCESS": "臨床試験成功",
    "CLINICAL_FAILURE": "臨床試験失敗",
    "PATENT_GRANTED": "特許取得",
}

POSITIVE_NEWS_TERMS = (
    "approval", "approved", "beats estimates", "earnings beat",
    "raises guidance", "raises price target", "price target to",
    "upgrade", "upgrades", "outperform", "buy rating", "record revenue",
    "contract award", "awarded a contract", "partnership", "acquisition",
    "share buyback", "positive clinical", "met primary endpoint",
)
NEGATIVE_NEWS_TERMS = (
    "rejection", "rejected", "misses estimates", "earnings miss",
    "cuts guidance", "lowers guidance", "cuts price target", "downgrade",
    "investigation", "public offering", "at-the-market", "reverse split",
    "delisting", "recall", "layoffs", "bankruptcy", "failed primary endpoint",
)


def _headline_event_type(text: str) -> str:
    lowered = text.casefold()
    categories = (
        (("price target", "upgrade", "downgrade", "rating"), "アナリスト評価"),
        (("earnings", "eps", "revenue", "guidance"), "決算・業績見通し"),
        (("fda", "sec ", "regulatory", "approval"), "規制・承認"),
        (("offering", "financing", "debt", "refinancing"), "資金調達"),
        (("merger", "acquisition", "buyback", "split"), "企業行動"),
        (("contract", "partnership", "alliance"), "契約・提携"),
        (("product", "clinical", "patent", "launch"), "製品・研究開発"),
    )
    for terms, label in categories:
        if any(term in lowered for term in terms):
            return label
    return "市場ニュース"


def _news_direction(
    headline: str,
    summary: str,
    sentiment: float,
    signed_score: float | None,
) -> tuple[str, float, str]:
    if signed_score is not None and abs(signed_score) >= 1:
        score = signed_score
        reason = "イベント分析モデル"
    elif abs(sentiment) >= 0.05:
        score = sentiment * 100
        reason = "ニュース感情分析"
    else:
        text = f"{headline} {summary}".casefold()
        positive = sum(term in text for term in POSITIVE_NEWS_TERMS)
        negative = sum(term in text for term in NEGATIVE_NEWS_TERMS)
        score = float((positive - negative) * 25)
        reason = "見出しキーワード分析" if positive or negative else "方向性を示す材料なし"
    if score >= 10:
        return "POSITIVE", min(100.0, score), reason
    if score <= -10:
        return "NEGATIVE", max(-100.0, score), reason
    return "NEUTRAL", score, reason


def market_news_payload(
    conn: sqlite3.Connection,
    *,
    hours: int = 24,
    now: datetime | None = None,
) -> dict:
    """Summarize stock-market news published in the requested rolling window."""
    if hours < 1 or hours > 168:
        raise ValueError("hours must be between 1 and 168")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    cutoff = current - timedelta(hours=hours)
    rows = conn.execute(
        """
        SELECT n.news_id, n.stock_id, n.published_at, n.headline, n.summary,
               n.source_name, n.source_url, n.sentiment, n.relevance_score,
               sm.ticker, COALESCE(sm.company_name, sm.ticker) AS company_name,
               COALESCE(NULLIF(sm.industry, ''), NULLIF(sm.sector, ''), '未分類') AS industry,
               ei.event_code,ei.signed_score,ei.materiality_score,ei.confidence,
               ei.evidence_json,ei.classification_method,ei.review_status,
               ei.model_version
        FROM news_item n
        JOIN stock_master sm ON sm.stock_id=n.stock_id
        LEFT JOIN event_intelligence ei ON ei.intelligence_id=(
            SELECT candidate.intelligence_id FROM event_intelligence candidate
            WHERE candidate.stock_id=n.stock_id AND candidate.title=n.headline
            ORDER BY (candidate.review_status='REVIEW_REQUIRED') ASC,
                     ABS(candidate.signed_score) DESC,
                     candidate.materiality_score DESC
            LIMIT 1
        )
        WHERE datetime(n.published_at) >= datetime(?)
          AND datetime(n.published_at) <= datetime(?)
        ORDER BY datetime(n.published_at) DESC, n.news_id DESC
        LIMIT 500
        """,
        (cutoff.isoformat(timespec="seconds"), current.isoformat(timespec="seconds")),
    ).fetchall()

    grouped: dict[tuple[str, str], dict] = {}
    for row in rows:
        headline = str(row["headline"] or "").strip()
        source_url = str(row["source_url"] or "").strip()
        key = (headline.casefold(), source_url)
        item = grouped.get(key)
        sentiment = _number(row["sentiment"])
        signed_score = (
            float(row["signed_score"]) if row["signed_score"] is not None else None
        )
        direction, direction_score, reason = _news_direction(
            headline, str(row["summary"] or ""), sentiment, signed_score,
        )
        materiality = _number(row["materiality_score"])
        impact_score = max(
            25.0,
            abs(direction_score),
            materiality,
            _number(row["relevance_score"]) * 100,
        )
        if item is None:
            event_code = str(row["event_code"] or "")
            summary = str(row["summary"] or "").strip()
            item = {
                "news_id": row["news_id"],
                "published_at": row["published_at"],
                "headline": headline,
                "summary": summary[:500],
                "source_name": row["source_name"] or "不明",
                "source_url": source_url or None,
                "event_type": EVENT_LABELS.get(event_code) or _headline_event_type(
                    f"{headline} {summary}"
                ),
                "event_code": event_code or None,
                "evaluation": direction,
                "evaluation_label": {
                    "POSITIVE": "好材料",
                    "NEGATIVE": "悪材料",
                    "NEUTRAL": "中立",
                }[direction],
                "evaluation_reason": reason,
                "direction_score": round(direction_score, 1),
                "impact_score": round(impact_score, 1),
                "classification_method": row["classification_method"] or "RULE",
                "classification_model": row["model_version"],
                "confidence": round(_number(row["confidence"]), 3),
                "review_status": row["review_status"] or "NOT_REQUIRED",
                "evidence_quotes": json.loads(row["evidence_json"] or "[]"),
                "tickers": [],
                "companies": [],
                "industries": [],
            }
            grouped[key] = item
        item["impact_score"] = round(max(item["impact_score"], impact_score), 1)
        for field, value in (
            ("tickers", row["ticker"]),
            ("companies", row["company_name"]),
            ("industries", row["industry"]),
        ):
            if value and value not in item[field]:
                item[field].append(value)

    for item in grouped.values():
        item["tickers"].sort()
        item["companies"].sort()
        item["industries"].sort()
    events = sorted(
        grouped.values(),
        key=lambda item: (item["published_at"], item["impact_score"]),
        reverse=True,
    )
    summary = {
        "total": len(events),
        "positive": sum(item["evaluation"] == "POSITIVE" for item in events),
        "negative": sum(item["evaluation"] == "NEGATIVE" for item in events),
        "neutral": sum(item["evaluation"] == "NEUTRAL" for item in events),
    }
    return {
        "window_hours": hours,
        "from": cutoff.isoformat(timespec="seconds"),
        "to": current.isoformat(timespec="seconds"),
        "generated_at": current.isoformat(timespec="seconds"),
        "summary": summary,
        "events": events,
    }


SCORE_ITEM_DEFINITIONS = (
    ("news_score", "ニュース材料", "材料の強さと方向性", 0.15),
    ("event_continuity_score", "イベント継続性", "材料が単発ではなく継続する可能性", 0.10),
    ("volume_score", "出来高", "通常時と比較した売買活発度", 0.20),
    ("float_score", "需給・規模", "時価総額を代理指標とした需給評価", 0.10),
    ("insider_score", "インサイダー動向", "内部者取引情報による評価", 0.08),
    ("technical_score", "テクニカル", "年初来変化と52週レンジ内の位置", 0.15),
    ("fundamental_score", "ファンダメンタル", "バリュエーションを中心とした基礎評価", 0.12),
    ("social_score", "ソーシャル", "市場での注目度・話題性", 0.05),
    ("option_score", "オプション", "オプション市場から見た期待度", 0.05),
)

_EXTERNAL_PRICE_CACHE: dict[tuple, tuple[float, list[dict], dict]] = {}
_EXTERNAL_PRICE_CACHE_LOCK = threading.Lock()
_EXTERNAL_PRICE_CACHE_SECONDS = 15 * 60


def _score_result(value: float, *, risk: bool = False) -> str:
    if risk:
        if value <= 25:
            return "低リスク"
        if value <= 50:
            return "中リスク"
        if value <= 75:
            return "高リスク"
        return "非常に高い"
    if value >= 75:
        return "強い"
    if value >= 55:
        return "良好"
    if value >= 40:
        return "中立"
    return "弱い"


def _score_reason(key: str, value: float, model_version: str) -> str:
    if key in {"news_score", "event_continuity_score", "insider_score", "social_score", "option_score"}:
        if model_version == "moomoo-universe-v1":
            return "現在のOpenDスクリーナーでは専用データを取得していないため、モデルの中立基準値で評価しています。"
    if key == "volume_score":
        return "出来高比率と売買代金から、足元の取引活発度を評価しています。"
    if key == "float_score":
        return "時価総額が大きいほど需給の安定性が高いものとして評価しています。"
    if key == "technical_score":
        return "年初来騰落率と52週高値・安値に対する現在位置を組み合わせています。"
    if key == "fundamental_score":
        return "主にPERの水準を使った簡易評価です。詳細な財務分析がある場合は別途スコアへ反映されます。"
    return "保存済みの評価値をモデルの重みに従って総合評価へ反映しています。"


def _external_history_period(as_of: str, days: int) -> str:
    try:
        cutoff = date.fromisoformat(as_of)
    except ValueError as exc:
        raise ValueError("as_of must be an ISO date") from exc
    span = max(0, (date.today() - cutoff).days) + days * 2
    if span <= 90:
        return "3mo"
    if span <= 180:
        return "6mo"
    if span <= 365:
        return "1y"
    if span <= 730:
        return "2y"
    return "max"


def _finite_or_none(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def external_price_history(
    ticker: str,
    as_of: str,
    days: int,
) -> tuple[list[dict], dict]:
    """Fetch daily prices from external providers without reading stock_daily."""
    configured = settings.market_data_provider.strip().lower()
    provider_specs = {
        "moomoo": (
            "moomoo OpenD",
            lambda: MoomooOpenDProvider(
                host=settings.moomoo_host,
                port=settings.moomoo_port,
                market=settings.moomoo_market,
                adjustment=settings.moomoo_adjustment,
                request_interval_seconds=settings.moomoo_request_interval_seconds,
            ),
        ),
        "yahoo": ("Yahoo Finance", YahooFinanceProvider),
    }
    order = [configured] if configured in provider_specs else []
    order.extend(name for name in ("moomoo", "yahoo") if name not in order)
    period = _external_history_period(as_of, days)
    cache_key = (ticker.upper(), as_of, days, tuple(order), period)
    now = time.monotonic()
    with _EXTERNAL_PRICE_CACHE_LOCK:
        cached = _EXTERNAL_PRICE_CACHE.get(cache_key)
    if cached and now - cached[0] < _EXTERNAL_PRICE_CACHE_SECONDS:
        rows, metadata = cached[1], dict(cached[2])
        metadata["cache_hit"] = True
        return list(rows), metadata

    errors: list[str] = []
    for provider_name in order:
        label, factory = provider_specs[provider_name]
        try:
            provider = factory()
            with provider if isinstance(provider, MoomooOpenDProvider) else _null_context(provider):
                frame = provider.history(ticker, period)
            frame = frame[frame["date"] <= as_of].tail(days)
            rows = [
                {
                    "date": str(row["date"]),
                    "open": _finite_or_none(row.get("open")),
                    "high": _finite_or_none(row.get("high")),
                    "low": _finite_or_none(row.get("low")),
                    "close": _finite_or_none(row.get("close")),
                    "volume": _finite_or_none(row.get("volume")),
                    "dollar_volume": None,
                }
                for _, row in frame.iterrows()
                if _finite_or_none(row.get("close")) is not None
            ]
            if not rows:
                raise MarketDataError(f"No prices at or before {as_of}.")
            metadata = {
                "provider": label,
                "provider_key": provider_name,
                "status": "LIVE",
                "cache_hit": False,
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "period": period,
                "error": None,
            }
            with _EXTERNAL_PRICE_CACHE_LOCK:
                _EXTERNAL_PRICE_CACHE[cache_key] = (now, rows, metadata)
            return rows, dict(metadata)
        except (MarketDataError, OSError, ValueError) as exc:
            errors.append(f"{label}: {exc}")
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    metadata = {
        "provider": " / ".join(provider_specs[name][0] for name in order),
        "provider_key": None,
        "status": "UNAVAILABLE",
        "cache_hit": False,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "period": period,
        "error": " | ".join(errors),
    }
    with _EXTERNAL_PRICE_CACHE_LOCK:
        _EXTERNAL_PRICE_CACHE[cache_key] = (now, [], metadata)
    return [], metadata


class _null_context:
    def __init__(self, value: object):
        self.value = value

    def __enter__(self):
        return self.value

    def __exit__(self, exc_type, exc, traceback):
        return False


def stock_detail_payload(
    conn: sqlite3.Connection,
    stock_id: int,
    *,
    as_of: str | None = None,
    score_date: str | None = None,
    days: int = 90,
    price_history_loader=None,
) -> dict:
    """Return explainable score details and point-in-time-safe price history."""
    apply_schema_migrations(conn)
    if days < 5 or days > 365:
        raise ValueError("days must be between 5 and 365")
    stock = conn.execute(
        """
        SELECT stock_id, ticker, COALESCE(company_name, ticker) AS company_name,
               COALESCE(exchange, '-') AS exchange
        FROM stock_master WHERE stock_id=?
        """,
        (stock_id,),
    ).fetchone()
    if not stock:
        raise ValueError("stock was not found")

    score_cutoff = score_date or as_of or date.today().isoformat()
    score = conn.execute(
        """
        SELECT * FROM score_daily
        WHERE stock_id=? AND score_date <= ?
        ORDER BY score_date DESC
        LIMIT 1
        """,
        (stock_id, score_cutoff),
    ).fetchone()
    market_cutoff = as_of or (score["score_date"] if score else date.today().isoformat())
    loader = price_history_loader or external_price_history
    price_rows, price_source = loader(stock["ticker"], market_cutoff, days)

    component_rows: dict[str, sqlite3.Row] = {}
    if score:
        component_rows = {
            row["component_name"].upper(): row
            for row in conn.execute(
                """
                SELECT * FROM score_component
                WHERE stock_id=? AND score_date=? AND model_version=?
                """,
                (stock_id, score["score_date"], score["model_version"]),
            )
        }
    component_aliases = {
        "news_score": "NEWS",
        "event_continuity_score": "EVENT_CONTINUITY",
        "volume_score": "VOLUME",
        "float_score": "FLOAT",
        "insider_score": "INSIDER",
        "technical_score": "TECHNICAL",
        "fundamental_score": "FUNDAMENTAL",
        "social_score": "SOCIAL",
        "option_score": "OPTION",
    }
    evaluation_items = []
    if score:
        for key, label, description, weight in SCORE_ITEM_DEFINITIONS:
            value = _number(score[key])
            stored = component_rows.get(component_aliases[key])
            evaluation_items.append(
                {
                    "key": key,
                    "label": label,
                    "description": description,
                    "score": round(value, 2),
                    "weight": weight,
                    "contribution": round(
                        _number(stored["points"], value * weight)
                        if stored
                        else value * weight,
                        2,
                    ),
                    "result": _score_result(value),
                    "reason": (
                        stored["explanation"]
                        if stored and stored["explanation"]
                        else _score_reason(key, value, score["model_version"])
                    ),
                }
            )
        risk_value = _number(score["risk_score"])
        risk_components = [
            row for name, row in component_rows.items() if name.endswith("_RISK")
        ]
        evaluation_items.append(
            {
                "key": "risk_score",
                "label": "総合リスク",
                "description": "希薄化・上場廃止・流動性・資金リスクの加重評価",
                "score": round(risk_value, 2),
                "weight": -0.45,
                "contribution": round(-risk_value * 0.45, 2),
                "result": _score_result(risk_value, risk=True),
                "reason": (
                    " / ".join(
                        row["explanation"]
                        for row in risk_components
                        if row["explanation"]
                    )
                    or "総合評価ではリスクスコアの45%を上昇期待から差し引きます。現行スコアでは個別リスク内訳が保存されていない場合があります。"
                ),
            }
        )

    closes = [float(row["close"]) for row in price_rows if row["close"] is not None]
    price_summary = {
        "points": len(closes),
        "first_close": closes[0] if closes else None,
        "last_close": closes[-1] if closes else None,
        "high": max(closes) if closes else None,
        "low": min(closes) if closes else None,
        "change_pct": (
            round((closes[-1] / closes[0] - 1) * 100, 2)
            if len(closes) >= 2 and closes[0]
            else None
        ),
    }
    return {
        "stock": dict(stock),
        "as_of": market_cutoff,
        "score": (
            {
                "score_date": score["score_date"],
                "model_version": score["model_version"],
                "alpha": score["alpha_score"],
                "risk": score["risk_score"],
                "net": score["net_score"],
                "rating": score["rating"],
                "explanation": score["explanation"] or "評価理由は保存されていません。",
            }
            if score
            else None
        ),
        "evaluation_items": evaluation_items,
        "price_history": price_rows,
        "price_summary": price_summary,
        "price_source": price_source,
    }


def run_scan(
    conn: sqlite3.Connection,
    thresholds: ScanThresholds,
    as_of: str | None = None,
    refresh_market: bool = False,
    progress=None,
    market_mode: str = "live",
    prior_market_error: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict:
    def check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise OperationCancelled("Scan cancelled by user.")

    check_cancelled()
    as_of = as_of or date.today().isoformat()
    apply_schema_migrations(conn)
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    news_sync = NewsSyncResult(0, 0, 0, 0)
    market_source = "moomoo" if not refresh_market else "stored"
    freshness = stored_market_freshness(conn, as_of)
    degraded = market_mode != "live"
    yahoo_result = None
    if refresh_market:
        if market_mode == "live":
            try:
                if progress:
                    progress("OPEND_CONNECTION", "RUNNING", "OpenDへの接続を確認しています")
                ensure_opend_running(
                    settings.moomoo_host, settings.moomoo_port,
                    settings.moomoo_opend_path,
                    settings.moomoo_opend_start_timeout_seconds,
                )
                check_cancelled()
                if progress:
                    progress("OPEND_CONNECTION", "COMPLETED", "OpenDへ接続しました")
                    progress("MARKET_UNIVERSE", "RUNNING", "米国株市場データを取得しています")
                sync_kwargs = {"snapshot_time": started_at}
                if cancel_check is not None:
                    sync_kwargs["cancel_check"] = cancel_check
                sync_us_universe(
                    conn, thresholds.max_price, as_of, **sync_kwargs
                )
                check_cancelled()
                conn.commit()
                market_source = "moomoo"
                if progress:
                    progress("MARKET_UNIVERSE", "COMPLETED", "市場データを更新しました")
            except MarketDataError as live_error:
                if progress:
                    progress("MARKET_UNIVERSE", "RUNNING", "Yahoo価格フォールバックを試行しています")
                if settings.yahoo_fallback_enabled:
                    try:
                        yahoo_kwargs = {}
                        if cancel_check is not None:
                            yahoo_kwargs["cancel_check"] = cancel_check
                        yahoo_result = refresh_scan_targets_from_yahoo(
                            conn, as_of, started_at, **yahoo_kwargs
                        )
                        check_cancelled()
                        conn.commit()
                        market_source = "yahoo"
                        degraded = True
                        if progress:
                            progress(
                                "MARKET_UNIVERSE", "PARTIAL",
                                f"moomoo失敗。Yahooで既存対象{yahoo_result['updated']}銘柄を更新しました",
                            )
                    except MarketDataError as yahoo_error:
                        raise MarketRefreshDecisionRequired(
                            f"市場データ更新に失敗しました: {live_error}",
                            {
                                "market_error": str(live_error),
                                "yahoo_error": str(yahoo_error),
                                "freshness": freshness,
                            },
                        ) from live_error
                else:
                    raise MarketRefreshDecisionRequired(
                        f"市場データ更新に失敗しました: {live_error}",
                        {"market_error": str(live_error), "freshness": freshness},
                    ) from live_error
        elif market_mode in {"stored", "news_only"}:
            if market_mode == "stored" and not freshness["usable"]:
                raise MarketRefreshDecisionRequired(
                    "保存データが古いため縮退スキャンを実行できません。ニュースのみ続行するか中止してください",
                    {"market_error": prior_market_error, "freshness": freshness},
                )
            if progress:
                progress("OPEND_CONNECTION", "SKIPPED", "縮退運転のためOpenD接続を省略しました")
                progress(
                    "MARKET_UNIVERSE", "PARTIAL" if market_mode == "stored" else "SKIPPED",
                    f"保存済み市場データを使用（基準日 {freshness['latest_market_date'] or '不明'}）"
                    if market_mode == "stored" else "市場価格を更新せずニュースのみ実行",
                )

    current_tickers = tuple(
        row[0] for row in conn.execute(
            "SELECT sm.ticker FROM scan_target st JOIN stock_master sm ON sm.stock_id=st.stock_id ORDER BY sm.ticker"
        )
    )
    if market_source == "moomoo":
        check_cancelled()
        if progress:
            progress("TARGET_SELECTION", "RUNNING", "スキャン対象を選定しています")
        update = update_scan_targets(conn, as_of, thresholds, scan_datetime=started_at)
        for row in conn.execute("SELECT stock_id FROM scan_target ORDER BY stock_id"):
            check_cancelled()
            recalculate_stock_score(conn, row["stock_id"], as_of)
        check_cancelled()
        conn.commit()
        if progress:
            progress(
                "TARGET_SELECTION", "COMPLETED",
                f"対象と統合スコアを更新しました（追加{len(update.added)}・除外{len(update.removed)}）",
            )
    else:
        check_cancelled()
        update = ScanTargetUpdate((), current_tickers, ())
        if progress:
            progress(
                "TARGET_SELECTION", "SKIPPED" if market_mode == "news_only" else "PARTIAL",
                "縮退運転のため対象銘柄を固定しました",
            )

    if market_mode == "news_only":
        if progress:
            progress("PRELIMINARY_ALERTS", "SKIPPED", "市場価格を更新していないため予備判定を省略しました")
    else:
        if progress:
            progress("PRELIMINARY_ALERTS", "RUNNING", "急変リスクを予備判定しています")
        generate_extreme_move_alerts(conn, as_of, as_of_time=started_at)
        check_cancelled()
        conn.commit()
        if progress:
            progress("PRELIMINARY_ALERTS", "COMPLETED", "急変リスクの予備判定が完了しました")
    if refresh_market:
        if progress:
            progress("NEWS_SYNC", "RUNNING", "上位候補のニュースと企業情報を取得しています")
        check_cancelled()
        news_kwargs = {}
        if cancel_check is not None:
            news_kwargs["cancel_check"] = cancel_check
        news_sync = sync_candidate_news(conn, as_of, **news_kwargs)
        check_cancelled()
        conn.commit()
        if progress:
            news_detail = news_sync.to_dict()
            failed_news = int(news_detail.get("failed", 0))
            news_status = "COMPLETED" if not failed_news else "PARTIAL"
            progress(
                "NEWS_SYNC", news_status,
                f"ニュース {news_detail.get('completed', 0)}/{news_detail.get('requested', 0)}銘柄・{news_detail.get('saved', 0)}件",
            )
            progress("FINAL_ALERTS", "RUNNING", "ニュースを反映して急変リスクを再判定しています")
        generate_extreme_move_alerts(conn, as_of, as_of_time=started_at)
        check_cancelled()
        conn.commit()
        if progress:
            progress(
                "FINAL_ALERTS", "PARTIAL" if market_mode == "news_only" else "COMPLETED",
                "ニュースを反映した急変リスクの再判定が完了しました",
            )
    if progress:
        progress("TOP20_SAVE", "RUNNING", "ランキングと履歴を保存しています")
    check_cancelled()
    results = _live_results(conn, as_of, started_at)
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
    previous_run_ids = [
        row["run_id"]
        for row in conn.execute(
            "SELECT run_id FROM scan_run WHERE scan_date=?",
            (as_of,),
        )
    ]
    if previous_run_ids:
        placeholders = ",".join("?" for _ in previous_run_ids)
        conn.execute(
            f"DELETE FROM scan_run_result WHERE run_id IN ({placeholders})",
            previous_run_ids,
        )
        conn.execute(
            f"DELETE FROM scan_run WHERE run_id IN ({placeholders})",
            previous_run_ids,
        )
    cursor = conn.execute(
        """
        INSERT INTO scan_run(
            scan_date, scan_datetime, started_at, completed_at,
            min_price, max_price,
            min_dollar_volume, min_market_cap, max_market_age_days,
            target_count, added_count, removed_count, evaluated_count, status
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
            freshness["business_days_old"] or 0,
            target_count,
            len(update.added),
            len(update.removed),
            evaluated_count,
            "PARTIAL" if degraded else "COMPLETED",
        ),
    )
    run_id = cursor.lastrowid
    conn.executemany(
        """
        INSERT INTO scan_run_result(
            run_id, stock_id, rank_no, scan_datetime,
            ticker, company_name, exchange, industry,
            price, previous_close, price_change, price_change_pct,
            extreme_move_risk_score, extreme_move_risk_level,
            upside_score, direction_label, predicted_for_date,
            extreme_move_factors_json,
            alpha_score, risk_score, net_score, dollar_volume,
            rating, target_status, added_date, last_qualified_date,
            score_date, market_date, explanation, is_listed,
            warning_free, data_current
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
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
                row["industry"],
                row["price"],
                row["previous_close"],
                row["price_change"],
                row["price_change_pct"],
                row["extreme_move_risk_score"],
                row["extreme_move_risk_level"],
                row["upside_score"],
                row["direction_label"],
                row["predicted_for_date"],
                json.dumps(row["extreme_move_factors"], ensure_ascii=False),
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
    conn.commit()
    if progress:
        progress("TOP20_SAVE", "COMPLETED", f"Top{len(results)}を保存しました")
    return {
        "run_id": run_id,
        "as_of": as_of,
        "scan_datetime": started_at,
        "updated_at": completed_at,
        "added": list(update.added),
        "retained": list(update.retained),
        "removed": list(update.removed),
        "news_sync": news_sync.to_dict(),
        "status": "PARTIAL" if degraded else "COMPLETED",
        "market_mode": market_mode,
        "market_source": market_source,
        "market_freshness": freshness,
        "yahoo_fallback": yahoo_result,
        "information_sources": information_source_status(),
    }
