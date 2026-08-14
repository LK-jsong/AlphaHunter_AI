from __future__ import annotations
import argparse, json, os, sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.sec_edgar import SecEdgarClient
from app.financial_engine.companyfacts import extract_metric_points
from app.config import settings
from app.sec_operations import (
    begin_job,
    finish_job,
    record_issue,
    sec_readiness,
    select_sec_stocks,
)

load_dotenv()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", action="append")
    p.add_argument("--all-active", action="store_true")
    p.add_argument("--scan-targets", action="store_true")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument(
        "--max-stocks", type=int, default=settings.financial_sync_stock_limit
    )
    args = p.parse_args()

    config = json.loads(
        (ROOT / "config/financial/concepts.json").read_text(encoding="utf-8")
    )["metrics"]
    with get_connection() as conn:
        stocks = select_sec_stocks(
            conn,
            tickers=args.ticker,
            scan_targets=args.scan_targets,
            all_active=args.all_active,
            max_stocks=args.max_stocks,
        )
        job_run_id = begin_job(conn, "SYNC_SEC_COMPANYFACTS", len(stocks))

    readiness = sec_readiness(os.getenv("SEC_USER_AGENT", ""))
    if not readiness.configured:
        with get_connection() as conn:
            record_issue(
                conn, job_run_id, None, "financial_fact", "SEC_NOT_CONFIGURED",
                "ERROR", readiness.message,
            )
            finish_job(conn, job_run_id, "SKIPPED", 0, readiness.message)
        print(json.dumps({
            "job_run_id": job_run_id, "status": "SKIPPED",
            "requested": len(stocks), "completed": 0, "failed": 0,
            "missing_cik": 0, "facts_imported": 0,
            "message": readiness.message,
        }, ensure_ascii=False))
        return

    client = SecEdgarClient(
        user_agent=os.getenv("SEC_USER_AGENT", ""),
        cache_dir=ROOT / os.getenv("SEC_CACHE_DIR", "data/sec_cache"),
        requests_per_second=float(os.getenv("SEC_REQUESTS_PER_SECOND", "5")),
    )
    completed = failed = missing_cik = facts_imported = 0

    for stock in stocks:
        if not stock["cik"]:
            print(f"[SKIP] {stock['ticker']}: missing CIK")
            missing_cik += 1
            with get_connection() as conn:
                record_issue(
                    conn, job_run_id, stock["stock_id"], "stock_master",
                    "MISSING_CIK", "WARN", f"{stock['ticker']}: CIK is missing",
                )
            continue
        try:
            raw = client.companyfacts(stock["cik"], use_cache=not args.no_cache)
            imported = 0
            with get_connection() as conn:
                for metric, spec in config.items():
                    points = extract_metric_points(
                        raw, metric, spec["aliases"], spec["units"],
                        {"10-K", "10-Q", "20-F", "40-F"}
                    )
                    for pt in points:
                        conn.execute(
                            """INSERT INTO financial_fact(
                                stock_id,metric_code,concept_code,unit,fact_value,
                                period_start,period_end,filed_date,available_time,
                                form_type,fiscal_year,fiscal_period,accession_no,frame
                            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT DO UPDATE SET fact_value=excluded.fact_value,
                                accession_no=excluded.accession_no,frame=excluded.frame""",
                            (
                                stock["stock_id"], metric, pt.concept, pt.unit,
                                pt.value, pt.start, pt.end, pt.filed,
                                pt.filed + "T00:00:00", pt.form, pt.fiscal_year,
                                pt.fiscal_period, pt.accession_no, pt.frame,
                            )
                        )
                        imported += 1
                conn.execute(
                    """INSERT INTO financial_sync_state(
                        stock_id,last_synced_at,last_status,facts_imported,error_message
                    ) VALUES(?,CURRENT_TIMESTAMP,'SUCCESS',?,NULL)
                    ON CONFLICT(stock_id) DO UPDATE SET
                        last_synced_at=CURRENT_TIMESTAMP,last_status='SUCCESS',
                        facts_imported=excluded.facts_imported,error_message=NULL""",
                    (stock["stock_id"], imported)
                )
            print(f"[OK] {stock['ticker']}: {imported} facts")
            completed += 1
            facts_imported += imported
        except Exception as exc:
            failed += 1
            with get_connection() as conn:
                conn.execute(
                    """INSERT INTO financial_sync_state(
                        stock_id,last_synced_at,last_status,error_message
                    ) VALUES(?,CURRENT_TIMESTAMP,'ERROR',?)
                    ON CONFLICT(stock_id) DO UPDATE SET
                        last_synced_at=CURRENT_TIMESTAMP,last_status='ERROR',
                        error_message=excluded.error_message""",
                    (stock["stock_id"], str(exc))
                )
                record_issue(
                    conn, job_run_id, stock["stock_id"], "financial_fact",
                    "PROVIDER_ERROR", "ERROR", f"{stock['ticker']}: {exc}",
                )
            print(f"[ERROR] {stock['ticker']}: {exc}")

    status = "PARTIAL" if failed or missing_cik else "SUCCESS"
    summary = {
        "job_run_id": job_run_id,
        "status": status,
        "requested": len(stocks),
        "completed": completed,
        "failed": failed,
        "missing_cik": missing_cik,
        "facts_imported": facts_imported,
    }
    with get_connection() as conn:
        finish_job(
            conn, job_run_id, status, facts_imported,
            json.dumps(summary, ensure_ascii=False),
        )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
