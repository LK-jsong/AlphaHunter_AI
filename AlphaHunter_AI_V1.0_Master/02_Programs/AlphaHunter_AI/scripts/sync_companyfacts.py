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

load_dotenv()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", action="append")
    p.add_argument("--all-active", action="store_true")
    p.add_argument("--scan-targets", action="store_true")
    p.add_argument("--no-cache", action="store_true")
    args = p.parse_args()

    config = json.loads(
        (ROOT / "config/financial/concepts.json").read_text(encoding="utf-8")
    )["metrics"]
    client = SecEdgarClient(
        user_agent=os.getenv("SEC_USER_AGENT", ""),
        cache_dir=ROOT / os.getenv("SEC_CACHE_DIR", "data/sec_cache"),
        requests_per_second=float(os.getenv("SEC_REQUESTS_PER_SECOND", "5")),
    )

    with get_connection() as conn:
        if args.ticker:
            marks = ",".join("?" for _ in args.ticker)
            stocks = conn.execute(
                f"SELECT stock_id,ticker,cik FROM stock_master WHERE ticker IN ({marks})",
                tuple(t.upper() for t in args.ticker),
            ).fetchall()
        elif args.scan_targets:
            stocks = conn.execute(
                """
                SELECT sm.stock_id,sm.ticker,sm.cik
                FROM scan_target st
                JOIN stock_master sm ON sm.stock_id=st.stock_id
                WHERE sm.is_active=1
                """
            ).fetchall()
        elif args.all_active:
            stocks = conn.execute(
                "SELECT stock_id,ticker,cik FROM stock_master WHERE is_active=1"
            ).fetchall()
        else:
            raise SystemExit("Specify --ticker, --scan-targets, or --all-active")

    for stock in stocks:
        if not stock["cik"]:
            print(f"[SKIP] {stock['ticker']}: missing CIK")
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
        except Exception as exc:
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
            print(f"[ERROR] {stock['ticker']}: {exc}")


if __name__ == "__main__":
    main()
