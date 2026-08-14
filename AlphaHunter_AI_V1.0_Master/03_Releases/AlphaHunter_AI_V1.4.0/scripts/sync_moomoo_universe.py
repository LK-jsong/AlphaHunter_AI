from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection
from app.moomoo_universe import sync_us_universe
from app.schema_migrations import apply_schema_migrations


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync the OpenD US stock universe.")
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--max-price", type=float, default=settings.scan_max_price)
    args = parser.parse_args()
    with get_connection() as conn:
        apply_schema_migrations(conn)
        result = sync_us_universe(conn, args.max_price, args.as_of)
    print(f"OpenD US universe: received={result.received}, saved={result.saved}")


if __name__ == "__main__":
    main()
