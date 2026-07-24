from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    p.add_argument("--limit", type=int, default=20)
    args = p.parse_args()

    with get_connection() as conn:
        rows = conn.execute(
            """SELECT sf.filing_date,sf.form_type,sf.accession_no,sf.status,
                      sf.sec_items,sf.archive_url,
                      COUNT(DISTINCT ei.intelligence_id) AS event_count
               FROM sec_filing sf
               JOIN stock_master sm ON sm.stock_id=sf.stock_id
               LEFT JOIN event_raw_document erd
                 ON erd.accession_no=sf.accession_no AND erd.source_type='SEC'
               LEFT JOIN event_intelligence ei
                 ON ei.document_id=erd.document_id
               WHERE sm.ticker=?
               GROUP BY sf.sec_filing_id
               ORDER BY sf.filing_date DESC
               LIMIT ?""",
            (args.ticker.upper(), args.limit),
        ).fetchall()

    print(f"SEC Filing Report: {args.ticker.upper()}")
    for row in rows:
        print(
            f"{row['filing_date']} | {row['form_type']:<10} | "
            f"{row['status']:<10} | events={row['event_count']} | "
            f"{row['accession_no']}"
        )


if __name__ == "__main__":
    main()
