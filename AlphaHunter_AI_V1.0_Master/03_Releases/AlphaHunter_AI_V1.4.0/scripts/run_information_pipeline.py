from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection
from app.news_intelligence import information_source_status, sync_candidate_news
from app.opend_process import ensure_opend_running
from app.schema_migrations import apply_schema_migrations
from app.sec_operations import sec_readiness


def _run(*args: str) -> None:
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def _sec_ready() -> bool:
    return sec_readiness(settings.sec_user_agent).configured


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sync official filings, top-candidate news, and event calendars."
    )
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--skip-sec", action="store_true")
    parser.add_argument("--skip-news", action="store_true")
    parser.add_argument("--no-cik-refresh", action="store_true")
    args = parser.parse_args()

    if not args.skip_sec:
        if not _sec_ready():
            print(
                "[SKIP] SEC_EDGAR: set SEC_USER_AGENT to an application name "
                "and real contact email."
            )
        else:
            if not args.no_cik_refresh:
                _run("scripts/update_cik_mapping.py")
            _run(
                "scripts/sync_sec_filings.py",
                "--scan-targets",
                "--max-stocks",
                str(settings.sec_sync_stock_limit),
                "--limit",
                str(settings.sec_filings_per_stock),
                "--no-cache",
            )

    if not args.skip_news:
        if not (
            settings.alpaca_api_key
            and settings.alpaca_api_secret
        ) and not settings.fmp_api_key:
            ensure_opend_running(
                settings.moomoo_host,
                settings.moomoo_port,
                settings.moomoo_opend_path,
                settings.moomoo_opend_start_timeout_seconds,
            )
        with get_connection() as conn:
            apply_schema_migrations(conn)
            result = sync_candidate_news(conn, args.as_of)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))

    print(json.dumps(
        {"information_sources": information_source_status()},
        ensure_ascii=False,
        indent=2,
    ))
    _run("scripts/ai_classification_status.py")


if __name__ == "__main__":
    main()
