from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.web_dashboard import default_thresholds, run_scan


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate next-day alerts and persist the daily Top20 snapshot."
    )
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args()
    with get_connection() as conn:
        result = run_scan(
            conn,
            default_thresholds(),
            as_of=args.as_of,
            refresh_market=False,
        )
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
