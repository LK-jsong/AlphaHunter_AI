from __future__ import annotations

from datetime import date, datetime, timezone
import math
import sqlite3
import threading
import time

from app.config import settings
from app.market_data import (
    MarketDataError,
    MoomooOpenDProvider,
    YahooFinanceProvider,
)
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
        "price": "COALESCE(md.close, st.reference_price, 0)",
        "dollar_volume": "COALESCE(md.dollar_volume, st.reference_dollar_volume, 0)",
        "net": "COALESCE(sd.net_score, -1)",
        "rating": "COALESCE(sd.rating, 'PENDING')",
        "added_date": "st.added_date",
        "last_qualified_date": "st.last_qualified_date",
    }
    if sort not in sort_columns:
        raise ValueError("unsupported sort column")
    if sort == "net" and direction == "desc":
        order_clause = (
            "COALESCE(sd.net_score, -1) DESC, "
            "COALESCE(md.close, st.reference_price, 0) ASC, "
            "sm.ticker COLLATE NOCASE ASC"
        )
    else:
        order_clause = (
            f"{sort_columns[sort]} {direction.upper()}, "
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
            "(UPPER(sm.ticker) LIKE UPPER(?) OR UPPER(COALESCE(sm.company_name, '')) LIKE UPPER(?))"
        )
        pattern = f"%{normalized_search}%"
        parameters.extend((pattern, pattern))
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
        latest_market AS (
            SELECT stock_id, MAX(trade_date) AS trade_date
            FROM stock_daily GROUP BY stock_id
        )
        SELECT st.stock_id, st.added_date, st.last_qualified_date,
               st.scan_datetime, st.reference_trade_date,
               st.reference_price, st.reference_dollar_volume,
               sm.ticker, COALESCE(sm.company_name, sm.ticker) AS company_name,
               COALESCE(sm.exchange, '-') AS exchange,
               md.trade_date AS market_date, md.close, md.dollar_volume,
               sd.score_date, sd.alpha_score, sd.risk_score, sd.net_score,
               COALESCE(sd.rating, 'PENDING') AS rating
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        LEFT JOIN latest_score ls ON ls.stock_id=st.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        LEFT JOIN latest_market lm ON lm.stock_id=st.stock_id
        LEFT JOIN stock_daily md
          ON md.stock_id=lm.stock_id AND md.trade_date=lm.trade_date
        {where_clause}
        ORDER BY {order_clause}
        LIMIT ? OFFSET ?
        """,
        [*parameters, page_size, offset],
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
                "price": _number(row["close"], _number(row["reference_price"])),
                "dollar_volume": _number(
                    row["dollar_volume"], _number(row["reference_dollar_volume"])
                ),
                "market_date": row["market_date"] or row["reference_trade_date"],
                "alpha": row["alpha_score"],
                "risk": row["risk_score"],
                "net": row["net_score"],
                "rating": row["rating"],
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
