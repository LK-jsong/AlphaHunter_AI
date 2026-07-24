from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.sec_edgar import SecEdgarClient

load_dotenv()


def main() -> None:
    client = SecEdgarClient(
        user_agent=os.getenv("SEC_USER_AGENT", ""),
        cache_dir=ROOT / os.getenv("SEC_CACHE_DIR", "data/sec_cache"),
        requests_per_second=float(os.getenv("SEC_REQUESTS_PER_SECOND", "5")),
    )
    raw = client.company_tickers()
    mapping = {
        item["ticker"].upper(): str(item["cik_str"]).zfill(10)
        for item in raw.values()
    }

    updated = 0
    with get_connection() as conn:
        stocks = conn.execute(
            "SELECT stock_id,ticker FROM stock_master"
        ).fetchall()
        for stock in stocks:
            cik = mapping.get(stock["ticker"].upper())
            if cik:
                conn.execute(
                    """UPDATE stock_master SET cik=?,updated_at=CURRENT_TIMESTAMP
                       WHERE stock_id=?""",
                    (cik, stock["stock_id"]),
                )
                updated += 1
    print(f"Updated CIK for {updated} stock(s).")


if __name__ == "__main__":
    main()
