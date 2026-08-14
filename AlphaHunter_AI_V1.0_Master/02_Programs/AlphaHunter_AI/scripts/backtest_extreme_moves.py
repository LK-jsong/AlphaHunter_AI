from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.extreme_move import backtest_extreme_move_alerts
from app.schema_migrations import apply_schema_migrations


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Point-in-time backtest for next-session 50% move alerts."
    )
    parser.add_argument(
        "--start", default=(date.today() - timedelta(days=365)).isoformat()
    )
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--risk-threshold", type=float, default=70.0)
    args = parser.parse_args()

    with get_connection() as conn:
        apply_schema_migrations(conn)
        result = backtest_extreme_move_alerts(
            conn,
            args.start,
            args.end,
            alert_threshold=args.risk_threshold,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
