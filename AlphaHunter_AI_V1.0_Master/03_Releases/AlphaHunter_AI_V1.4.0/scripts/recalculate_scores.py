from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.score_engine import MODEL_VERSION, recalculate_stock_score


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Recalculate point-in-time market/event/financial scores."
    )
    parser.add_argument("--scan-targets", action="store_true")
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args()
    with get_connection() as conn:
        if args.scan_targets:
            stocks = conn.execute(
                """SELECT sm.stock_id,sm.ticker FROM scan_target st
                   JOIN stock_master sm ON sm.stock_id=st.stock_id
                   WHERE sm.is_active=1 ORDER BY sm.ticker"""
            ).fetchall()
        else:
            stocks = conn.execute(
                "SELECT stock_id,ticker FROM stock_master WHERE is_active=1 ORDER BY ticker"
            ).fetchall()
        completed = skipped = 0
        coverage = []
        for stock in stocks:
            result = recalculate_stock_score(conn, stock["stock_id"], args.as_of)
            if result is None:
                skipped += 1
                continue
            completed += 1
            coverage.append(result.alpha_coverage)
    print(json.dumps({
        "status": "SUCCESS",
        "model_version": MODEL_VERSION,
        "requested": len(stocks),
        "completed": completed,
        "skipped_no_market_data": skipped,
        "average_alpha_coverage": round(sum(coverage) / len(coverage), 2) if coverage else 0,
        "failed": 0,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
