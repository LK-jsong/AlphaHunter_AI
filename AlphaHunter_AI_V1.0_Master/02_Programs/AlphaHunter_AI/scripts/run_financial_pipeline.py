from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.sec_operations import sec_readiness


def run(*args: str) -> None:
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the operational SEC and financial pipeline for top scan targets."
    )
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--limit", type=int, default=settings.sec_sync_stock_limit)
    parser.add_argument("--filings-per-stock", type=int, default=settings.sec_filings_per_stock)
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()

    readiness = sec_readiness(settings.sec_user_agent)
    if not readiness.configured:
        print(json.dumps({
            "status": "BLOCKED",
            "readiness": readiness.to_dict(),
            "next_action": "Set SEC_USER_AGENT in .env and rerun this command.",
        }, ensure_ascii=False, indent=2))
        raise SystemExit(2)

    run("scripts/update_cik_mapping.py")
    sec_args = [
        "scripts/sync_sec_filings.py", "--scan-targets", "--max-stocks",
        str(args.limit), "--limit", str(args.filings_per_stock),
    ]
    fact_args = [
        "scripts/sync_companyfacts.py", "--scan-targets", "--max-stocks",
        str(args.limit),
    ]
    if args.no_cache:
        sec_args.append("--no-cache")
        fact_args.append("--no-cache")
    run(*sec_args)
    run(*fact_args)
    run(
        "scripts/analyze_financials.py", "--scan-targets", "--max-stocks",
        str(args.limit), "--as-of", args.as_of,
    )
    run("scripts/recalculate_scores.py", "--scan-targets", "--as-of", args.as_of)
    run("scripts/finalize_daily_scan.py", "--as-of", args.as_of)
    run("scripts/sec_financial_status.py", "--limit", str(args.limit))


if __name__ == "__main__":
    main()
