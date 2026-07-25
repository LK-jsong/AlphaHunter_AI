from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection
from app.scan_targets import ScanThresholds, update_scan_targets
from app.schema_migrations import apply_schema_migrations


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Create or refresh the persistent scan target list.")
    p.add_argument("--as-of", default=date.today().isoformat())
    p.add_argument("--max-price", type=float, default=settings.scan_max_price)
    return p


def main() -> None:
    args = parser().parse_args()
    thresholds = ScanThresholds(max_price=args.max_price)
    with get_connection() as conn:
        apply_schema_migrations(conn)
        result = update_scan_targets(conn, args.as_of, thresholds)

    print(f"Scan target update - as_of={args.as_of}")
    print(f"Added ({len(result.added)}): {', '.join(result.added) or '-'}")
    print(f"Retained ({len(result.retained)}): {', '.join(result.retained) or '-'}")
    print(f"Removed ({len(result.removed)}): {', '.join(result.removed) or '-'}")
    print(f"Active targets: {len(result.added) + len(result.retained)}")


if __name__ == "__main__":
    main()
