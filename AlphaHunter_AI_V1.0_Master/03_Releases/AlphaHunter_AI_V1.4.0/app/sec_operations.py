from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import sqlite3


@dataclass(frozen=True)
class SecReadiness:
    configured: bool
    status: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


def sec_readiness(user_agent: str) -> SecReadiness:
    value = (user_agent or "").strip()
    lowered = value.lower()
    email = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", value, re.I)
    if not value or not email or "your-email" in lowered or "example.com" in lowered:
        return SecReadiness(
            False,
            "NEEDS_CONFIGURATION",
            "SEC_USER_AGENTにアプリケーション名と実在する連絡先メールを設定してください",
        )
    application = value[: email.start()].strip(" ()[]<>;,-")
    if len(application) < 3:
        return SecReadiness(
            False,
            "INVALID",
            "SEC_USER_AGENTにはメールアドレスだけでなくアプリケーション名も必要です",
        )
    return SecReadiness(True, "READY", "SEC EDGARへのアクセス設定は有効です")


def select_sec_stocks(
    conn: sqlite3.Connection,
    *,
    tickers: list[str] | None = None,
    scan_targets: bool = False,
    all_active: bool = False,
    max_stocks: int | None = None,
) -> list[sqlite3.Row]:
    if tickers:
        marks = ",".join("?" for _ in tickers)
        rows = conn.execute(
            f"""
            SELECT sm.stock_id,sm.ticker,sm.cik
            FROM stock_master sm
            WHERE sm.ticker IN ({marks})
            ORDER BY sm.ticker
            """,
            tuple(ticker.upper() for ticker in tickers),
        ).fetchall()
    elif scan_targets:
        rows = conn.execute(
            """
            SELECT sm.stock_id,sm.ticker,sm.cik
            FROM scan_target st
            JOIN stock_master sm ON sm.stock_id=st.stock_id
            LEFT JOIN score_daily sd ON sd.stock_id=sm.stock_id
              AND sd.score_date=(
                SELECT MAX(sd2.score_date) FROM score_daily sd2
                WHERE sd2.stock_id=sm.stock_id
              )
            WHERE sm.is_active=1
            ORDER BY COALESCE(sd.net_score,-1) DESC,sm.ticker
            """
        ).fetchall()
    elif all_active:
        rows = conn.execute(
            """
            SELECT sm.stock_id,sm.ticker,sm.cik
            FROM stock_master sm
            WHERE sm.is_active=1
            ORDER BY sm.ticker
            """
        ).fetchall()
    else:
        raise ValueError("Specify --ticker, --scan-targets, or --all-active")
    return list(rows[:max_stocks] if max_stocks else rows)


def begin_job(conn: sqlite3.Connection, job_name: str, rows_read: int) -> int:
    cursor = conn.execute(
        "INSERT INTO job_run(job_name,status,rows_read) VALUES(?,'RUNNING',?)",
        (job_name, rows_read),
    )
    return int(cursor.lastrowid)


def finish_job(
    conn: sqlite3.Connection,
    job_run_id: int,
    status: str,
    rows_written: int,
    message: str,
) -> None:
    conn.execute(
        """
        UPDATE job_run SET finished_at=CURRENT_TIMESTAMP,status=?,rows_written=?,message=?
        WHERE job_run_id=?
        """,
        (status, rows_written, message, job_run_id),
    )


def record_issue(
    conn: sqlite3.Connection,
    job_run_id: int,
    stock_id: int | None,
    table_name: str,
    issue_type: str,
    severity: str,
    message: str,
) -> None:
    conn.execute(
        """
        INSERT INTO data_quality_issue(
            job_run_id,stock_id,table_name,issue_type,severity,message
        ) VALUES(?,?,?,?,?,?)
        """,
        (job_run_id, stock_id, table_name, issue_type, severity, message[:2000]),
    )


def sec_financial_status(
    conn: sqlite3.Connection, user_agent: str, operational_limit: int
) -> dict:
    readiness = sec_readiness(user_agent)
    selected = select_sec_stocks(
        conn, scan_targets=True, max_stocks=operational_limit
    )
    selected_ids = [int(row["stock_id"]) for row in selected]

    def count(sql: str, params: tuple = ()) -> int:
        return int(conn.execute(sql, params).fetchone()[0])

    selected_with_cik = sum(bool(row["cik"] and str(row["cik"]).strip()) for row in selected)
    status = {
        "readiness": readiness.to_dict(),
        "operational_limit": operational_limit,
        "stock_master": {
            "active": count("SELECT COUNT(*) FROM stock_master WHERE is_active=1"),
            "active_with_cik": count(
                """SELECT COUNT(*) FROM stock_master WHERE is_active=1
                   AND cik IS NOT NULL AND TRIM(cik)<>''"""
            ),
            "scan_targets": count("SELECT COUNT(*) FROM scan_target"),
            "selected": len(selected),
            "selected_with_cik": selected_with_cik,
        },
        "sec": {
            "filings": count("SELECT COUNT(*) FROM sec_filing"),
            "parsed": count("SELECT COUNT(*) FROM sec_filing WHERE status='PARSED'"),
            "sync_success": count(
                "SELECT COUNT(*) FROM sec_sync_state WHERE last_status='SUCCESS'"
            ),
            "sync_errors": count(
                "SELECT COUNT(*) FROM sec_sync_state WHERE last_status='ERROR'"
            ),
        },
        "financial": {
            "facts": count("SELECT COUNT(*) FROM financial_fact"),
            "stocks_with_facts": count(
                "SELECT COUNT(DISTINCT stock_id) FROM financial_fact"
            ),
            "analyses": count("SELECT COUNT(*) FROM financial_analysis"),
            "sync_success": count(
                "SELECT COUNT(*) FROM financial_sync_state WHERE last_status='SUCCESS'"
            ),
            "sync_errors": count(
                "SELECT COUNT(*) FROM financial_sync_state WHERE last_status='ERROR'"
            ),
        },
        "open_quality_issues": count(
            """SELECT COUNT(*) FROM data_quality_issue
               WHERE resolved=0 AND table_name IN ('stock_master','sec_filing','financial_fact')"""
        ),
    }
    if selected_ids:
        marks = ",".join("?" for _ in selected_ids)
        status["selected_coverage"] = {
            "with_filings": count(
                f"SELECT COUNT(DISTINCT stock_id) FROM sec_filing WHERE stock_id IN ({marks})",
                tuple(selected_ids),
            ),
            "with_facts": count(
                f"SELECT COUNT(DISTINCT stock_id) FROM financial_fact WHERE stock_id IN ({marks})",
                tuple(selected_ids),
            ),
            "with_analysis": count(
                f"SELECT COUNT(DISTINCT stock_id) FROM financial_analysis WHERE stock_id IN ({marks})",
                tuple(selected_ids),
            ),
        }
    else:
        status["selected_coverage"] = {
            "with_filings": 0, "with_facts": 0, "with_analysis": 0,
        }
    return status
