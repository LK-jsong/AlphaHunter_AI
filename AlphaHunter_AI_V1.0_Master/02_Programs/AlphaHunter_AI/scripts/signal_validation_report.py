from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.schema_migrations import apply_schema_migrations


def main() -> None:
    parser = argparse.ArgumentParser(description="Report live signal validation accuracy.")
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--include-signal-types", action="store_true")
    args = parser.parse_args()
    with get_connection() as conn:
        apply_schema_migrations(conn)
        rows = conn.execute(
            """SELECT * FROM signal_validation_summary
               WHERE as_of_date=?
                 AND (?=1 OR segment_type='ALL')
               ORDER BY CASE segment_type WHEN 'ALL' THEN 0 ELSE 1 END,
                        segment_value,horizon_days""",
            (args.as_of, int(args.include_signal_types)),
        ).fetchall()
        counts = conn.execute(
            """SELECT
                 COUNT(*) total,
                 COUNT(CASE WHEN EXISTS(
                   SELECT 1 FROM signal_outcome_horizon soh
                   WHERE soh.signal_id=ts.signal_id AND soh.exit_date<=?
                 ) THEN 1 END) started,
                 COUNT(CASE WHEN EXISTS(
                   SELECT 1 FROM signal_outcome_horizon soh
                   WHERE soh.signal_id=ts.signal_id AND soh.horizon_days=20
                     AND soh.exit_date<=?
                 ) THEN 1 END) completed
               FROM trade_signal ts WHERE date(ts.signal_time)<?""",
            (args.as_of, args.as_of, args.as_of),
        ).fetchone()
        states = {
            "PENDING": counts["total"] - counts["started"],
            "PARTIAL": counts["started"] - counts["completed"],
            "COMPLETED": counts["completed"],
        }
    payload = {
        "as_of_date": args.as_of,
        "signal_status": states,
        "accuracy": [dict(row) for row in rows],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
