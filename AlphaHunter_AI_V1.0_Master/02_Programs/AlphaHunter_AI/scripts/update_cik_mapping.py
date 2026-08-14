from __future__ import annotations

import os
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.sec_edgar import SecEdgarClient
from app.sec_operations import begin_job, finish_job, record_issue, sec_readiness

load_dotenv()


def main() -> None:
    user_agent = os.getenv("SEC_USER_AGENT", "")
    with get_connection() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM stock_master").fetchone()[0])
        job_run_id = begin_job(conn, "UPDATE_SEC_CIK_MAPPING", total)
    readiness = sec_readiness(user_agent)
    if not readiness.configured:
        with get_connection() as conn:
            record_issue(
                conn, job_run_id, None, "stock_master", "SEC_NOT_CONFIGURED",
                "ERROR", readiness.message,
            )
            finish_job(conn, job_run_id, "SKIPPED", 0, readiness.message)
        print(json.dumps({
            "job_run_id": job_run_id, "status": "SKIPPED",
            "requested": total, "completed": 0, "failed": 0,
            "updated": 0, "message": readiness.message,
        }, ensure_ascii=False))
        return
    client = SecEdgarClient(
        user_agent=user_agent,
        cache_dir=ROOT / os.getenv("SEC_CACHE_DIR", "data/sec_cache"),
        requests_per_second=float(os.getenv("SEC_REQUESTS_PER_SECOND", "5")),
    )
    try:
        raw = client.company_tickers()
    except Exception as exc:
        with get_connection() as conn:
            record_issue(
                conn, job_run_id, None, "stock_master", "PROVIDER_ERROR",
                "ERROR", str(exc),
            )
            finish_job(conn, job_run_id, "FAILED", 0, str(exc))
        print(json.dumps({
            "job_run_id": job_run_id, "status": "FAILED",
            "requested": total, "completed": 0, "failed": 1,
            "updated": 0, "message": str(exc),
        }, ensure_ascii=False))
        raise SystemExit(1)
    mapping = {
        item["ticker"].upper(): str(item["cik_str"]).zfill(10)
        for item in raw.values()
    }

    updated = 0
    with get_connection() as conn:
        stocks = conn.execute(
            "SELECT stock_id,ticker FROM stock_master"
        ).fetchall()
        for stock in stocks:
            cik = mapping.get(stock["ticker"].upper())
            if cik:
                conn.execute(
                    """UPDATE stock_master SET cik=?,updated_at=CURRENT_TIMESTAMP
                       WHERE stock_id=?""",
                    (cik, stock["stock_id"]),
                )
                updated += 1
        active_missing = int(conn.execute(
            """
            SELECT COUNT(*) FROM stock_master
            WHERE is_active=1 AND (cik IS NULL OR TRIM(cik)='')
            """
        ).fetchone()[0])
        if active_missing:
            record_issue(
                conn, job_run_id, None, "stock_master", "CIK_COVERAGE_GAP",
                "WARN", f"Active stocks without CIK: {active_missing}",
            )
        finish_job(
            conn, job_run_id, "PARTIAL" if active_missing else "SUCCESS", updated,
            f"Updated={updated}; active_missing={active_missing}",
        )
    print(json.dumps({
        "job_run_id": job_run_id,
        "status": "PARTIAL" if active_missing else "SUCCESS",
        "requested": total,
        "completed": updated,
        "failed": 0,
        "updated": updated,
        "active_missing": active_missing,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
