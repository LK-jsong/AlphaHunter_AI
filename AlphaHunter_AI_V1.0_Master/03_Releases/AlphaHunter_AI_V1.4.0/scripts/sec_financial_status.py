from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection
from app.sec_operations import sec_financial_status


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Report SEC/financial readiness and database coverage without exposing credentials."
    )
    parser.add_argument("--limit", type=int, default=settings.sec_sync_stock_limit)
    args = parser.parse_args()
    with get_connection() as conn:
        result = sec_financial_status(conn, settings.sec_user_agent, args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
