from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bs4 import BeautifulSoup
from dotenv import load_dotenv

from app.db import get_connection
from app.sec_edgar import (
    SecEdgarClient,
    parse_filing_html,
    parse_form4_xml,
    parse_recent_filings,
    split_8k_items,
)
from app.sec_edgar.form_mapping import EIGHT_K_ITEM_HINTS
from app.event_engine import build_event_classifier, score_event
from app.config import settings
from app.sec_operations import (
    begin_job,
    finish_job,
    record_issue,
    sec_readiness,
    select_sec_stocks,
)

load_dotenv()


DEFAULT_FORMS = {
    "8-K", "10-K", "10-Q", "S-1", "S-3", "424B5",
    "4", "4/A", "SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G",
}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Incrementally sync SEC EDGAR filings.")
    p.add_argument("--ticker", action="append")
    p.add_argument("--all-active", action="store_true")
    p.add_argument("--scan-targets", action="store_true")
    p.add_argument("--max-stocks", type=int, default=settings.sec_sync_stock_limit)
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--no-cache", action="store_true")
    return p.parse_args()


def archive_url(cik: str, accession_no: str, filename: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{accession_no.replace('-', '')}/{filename}"
    )


def html_to_text(content: bytes) -> str:
    return parse_filing_html(content).plain_text


def main() -> None:
    args = parse_args()
    user_agent = os.getenv("SEC_USER_AGENT", "")
    with get_connection() as conn:
        stocks = select_sec_stocks(
            conn,
            tickers=args.ticker,
            scan_targets=args.scan_targets,
            all_active=args.all_active,
            max_stocks=args.max_stocks,
        )
        job_run_id = begin_job(conn, "SYNC_SEC_FILINGS", len(stocks))

    readiness = sec_readiness(user_agent)
    if not readiness.configured:
        with get_connection() as conn:
            record_issue(
                conn, job_run_id, None, "sec_filing", "SEC_NOT_CONFIGURED",
                "ERROR", readiness.message,
            )
            finish_job(conn, job_run_id, "SKIPPED", 0, readiness.message)
        print(json.dumps({
            "job_run_id": job_run_id, "status": "SKIPPED",
            "requested": len(stocks), "completed": 0, "failed": 0,
            "missing_cik": 0, "filings_imported": 0,
            "message": readiness.message,
        }, ensure_ascii=False))
        return

    client = SecEdgarClient(
        user_agent=user_agent,
        cache_dir=ROOT / os.getenv("SEC_CACHE_DIR", "data/sec_cache"),
        requests_per_second=float(os.getenv("SEC_REQUESTS_PER_SECOND", "5")),
    )
    classifier = build_event_classifier()
    completed = failed = missing_cik = filings_imported = 0

    for stock in stocks:
        if not stock["cik"]:
            print(f"[SKIP] {stock['ticker']}: CIK is missing")
            missing_cik += 1
            with get_connection() as conn:
                record_issue(
                    conn, job_run_id, stock["stock_id"], "stock_master",
                    "MISSING_CIK", "WARN", f"{stock['ticker']}: CIK is missing",
                )
            continue

        try:
            submissions = client.company_submissions(
                stock["cik"], use_cache=not args.no_cache
            )
            filings = parse_recent_filings(
                submissions, allowed_forms=DEFAULT_FORMS
            )[: args.limit]

            for filing in reversed(filings):
                with get_connection() as conn:
                    exists = conn.execute(
                        "SELECT sec_filing_id,status FROM sec_filing WHERE accession_no=?",
                        (filing.accession_no,),
                    ).fetchone()
                    if exists and exists["status"] == "PARSED":
                        continue

                content = client.archive_bytes(
                    filing.cik,
                    filing.accession_no,
                    filing.primary_document,
                    use_cache=not args.no_cache,
                )
                digest = hashlib.sha256(content).hexdigest()
                url = archive_url(
                    filing.cik, filing.accession_no, filing.primary_document
                )

                with get_connection() as conn:
                    cur = conn.execute(
                        """INSERT INTO sec_filing(
                            stock_id,cik,accession_no,form_type,filing_date,
                            report_date,acceptance_datetime,available_time,
                            primary_document,primary_doc_description,sec_items,
                            file_number,archive_url,status,content_hash,downloaded_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'DOWNLOADED',?,CURRENT_TIMESTAMP)
                        ON CONFLICT(accession_no) DO UPDATE SET
                            status='DOWNLOADED',content_hash=excluded.content_hash,
                            downloaded_at=CURRENT_TIMESTAMP,error_message=NULL
                        RETURNING sec_filing_id""",
                        (
                            stock["stock_id"], filing.cik, filing.accession_no,
                            filing.form, filing.filing_date, filing.report_date,
                            filing.acceptance_datetime, filing.available_time,
                            filing.primary_document, filing.primary_doc_description,
                            filing.items, filing.file_number, url, digest,
                        ),
                    )
                    sec_filing_id = cur.fetchone()[0]

                if filing.form in {"4", "4/A"}:
                    transactions = parse_form4_xml(content)
                    with get_connection() as conn:
                        for tx in transactions:
                            conn.execute(
                                """INSERT INTO sec_form4_transaction(
                                    sec_filing_id,stock_id,owner_name,owner_role,
                                    transaction_date,security_title,transaction_code,
                                    acquired_disposed,shares,price,transaction_value,
                                    direct_or_indirect,is_derivative
                                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (
                                    sec_filing_id, stock["stock_id"], tx.owner_name,
                                    tx.owner_role, tx.transaction_date, tx.security_title,
                                    tx.transaction_code, tx.acquired_disposed, tx.shares,
                                    tx.price, tx.value, tx.direct_or_indirect,
                                    int(tx.is_derivative),
                                ),
                            )
                            conn.execute(
                                """INSERT INTO insider_trade(
                                    stock_id,filing_date,transaction_date,insider_name,
                                    insider_role,transaction_code,shares,price,
                                    transaction_value,ownership_type,source_url
                                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                                (
                                    stock["stock_id"], filing.filing_date,
                                    tx.transaction_date, tx.owner_name, tx.owner_role,
                                    tx.transaction_code, tx.shares, tx.price, tx.value,
                                    tx.direct_or_indirect, url,
                                ),
                            )
                    text = " ".join(
                        f"transaction code {tx.transaction_code} "
                        f"{'acquired' if tx.acquired_disposed == 'A' else 'disposed'}"
                        for tx in transactions
                    )
                else:
                    parsed = parse_filing_html(content)
                    text = parsed.plain_text
                    if filing.form == "8-K":
                        sections = split_8k_items(text)
                        with get_connection() as conn:
                            for item_code, section in sections.items():
                                conn.execute(
                                    """INSERT INTO sec_8k_item(
                                        sec_filing_id,item_code,item_hint,section_text
                                    ) VALUES(?,?,?,?)
                                    ON CONFLICT(sec_filing_id,item_code) DO UPDATE SET
                                        section_text=excluded.section_text,
                                        item_hint=excluded.item_hint""",
                                    (
                                        sec_filing_id, item_code,
                                        EIGHT_K_ITEM_HINTS.get(item_code), section,
                                    ),
                                )

                candidates = classifier.classify(
                    text, source_type="SEC", form_type=filing.form
                )

                with get_connection() as conn:
                    raw_cur = conn.execute(
                        """INSERT INTO event_raw_document(
                            stock_id,source_type,form_type,accession_no,published_at,
                            available_time,source_url,title,raw_text,content_hash
                        ) VALUES(?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(source_type,accession_no) DO UPDATE SET
                            raw_text=excluded.raw_text,content_hash=excluded.content_hash
                        RETURNING document_id""",
                        (
                            stock["stock_id"], "SEC", filing.form,
                            filing.accession_no, filing.filing_date,
                            filing.available_time, url,
                            filing.primary_doc_description or filing.form,
                            text, digest,
                        ),
                    )
                    document_id = raw_cur.fetchone()[0]

                    for candidate in candidates:
                        repeat = conn.execute(
                            """SELECT COUNT(*) FROM event_intelligence
                               WHERE stock_id=? AND event_code=?
                               AND available_time >= datetime(?, '-30 days')
                               AND available_time < ?""",
                            (
                                stock["stock_id"], candidate.event_code,
                                filing.available_time, filing.available_time,
                            ),
                        ).fetchone()[0]
                        decision = score_event(candidate, repeat, 1.0)
                        conn.execute(
                            """INSERT INTO event_intelligence(
                                stock_id,document_id,event_code,category_code,
                                polarity,signed_score,confidence,materiality_score,
                                severity,repeat_count_30d,event_time,available_time,
                                title,summary,evidence_json,explanation,
                                model_version,classification_method,
                                review_status,ai_request_id
                            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(stock_id,document_id,event_code) DO UPDATE SET
                                signed_score=excluded.signed_score,
                                confidence=excluded.confidence,
                                materiality_score=excluded.materiality_score,
                                severity=excluded.severity,
                                repeat_count_30d=excluded.repeat_count_30d,
                                explanation=excluded.explanation,
                                evidence_json=excluded.evidence_json,
                                model_version=excluded.model_version,
                                classification_method=excluded.classification_method,
                                review_status=excluded.review_status,
                                ai_request_id=excluded.ai_request_id""",
                            (
                                stock["stock_id"], document_id,
                                candidate.event_code, candidate.category_code,
                                candidate.polarity, decision.signed_score,
                                decision.confidence, decision.materiality_score,
                                decision.severity, repeat, filing.filing_date,
                                filing.available_time, candidate.title,
                                candidate.summary,
                                __import__("json").dumps(
                                    candidate.evidence or [], ensure_ascii=False
                                ),
                                decision.explanation,
                                candidate.model_version,
                                candidate.classification_method,
                                "REVIEW_REQUIRED" if candidate.requires_review else "AUTO_ACCEPTED",
                                candidate.ai_request_id,
                            ),
                        )

                    conn.execute(
                        """UPDATE sec_filing SET status='PARSED',
                           parsed_at=CURRENT_TIMESTAMP,updated_at=CURRENT_TIMESTAMP
                           WHERE sec_filing_id=?""",
                        (sec_filing_id,),
                    )
                    conn.execute(
                        """INSERT INTO sec_sync_state(
                            stock_id,last_accession_no,last_filing_date,
                            last_synced_at,last_status,error_message
                        ) VALUES(?,?,?,CURRENT_TIMESTAMP,'SUCCESS',NULL)
                        ON CONFLICT(stock_id) DO UPDATE SET
                            last_accession_no=excluded.last_accession_no,
                            last_filing_date=excluded.last_filing_date,
                            last_synced_at=CURRENT_TIMESTAMP,
                            last_status='SUCCESS',error_message=NULL""",
                        (
                            stock["stock_id"], filing.accession_no,
                            filing.filing_date,
                        ),
                    )
                print(
                    f"[OK] {stock['ticker']} {filing.form} "
                    f"{filing.accession_no}: {len(candidates)} event(s)"
                )
                filings_imported += 1

            if not filings:
                with get_connection() as conn:
                    conn.execute(
                        """INSERT INTO sec_sync_state(
                            stock_id,last_synced_at,last_status,error_message
                        ) VALUES(?,CURRENT_TIMESTAMP,'SUCCESS',NULL)
                        ON CONFLICT(stock_id) DO UPDATE SET
                            last_synced_at=CURRENT_TIMESTAMP,
                            last_status='SUCCESS',error_message=NULL""",
                        (stock["stock_id"],),
                    )
            completed += 1

        except Exception as exc:
            failed += 1
            with get_connection() as conn:
                conn.execute(
                    """INSERT INTO sec_sync_state(
                        stock_id,last_synced_at,last_status,error_message
                    ) VALUES(?,CURRENT_TIMESTAMP,'ERROR',?)
                    ON CONFLICT(stock_id) DO UPDATE SET
                        last_synced_at=CURRENT_TIMESTAMP,last_status='ERROR',
                        error_message=excluded.error_message""",
                    (stock["stock_id"], str(exc)),
                )
                record_issue(
                    conn, job_run_id, stock["stock_id"], "sec_filing",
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
        "filings_imported": filings_imported,
    }
    with get_connection() as conn:
        finish_job(
            conn, job_run_id, status, filings_imported,
            json.dumps(summary, ensure_ascii=False),
        )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
