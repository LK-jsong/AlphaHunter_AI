from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import date
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.daily_history import select_history_targets, sync_daily_history
from app.db import get_connection
from app.market_data import CsvProvider, MoomooOpenDProvider, YahooFinanceProvider
from app.opend_process import ensure_opend_running
from app.schema_migrations import apply_schema_migrations


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backfill or incrementally sync final adjusted daily OHLCV."
    )
    parser.add_argument("--ticker", action="append")
    parser.add_argument("--all-active", action="store_true")
    parser.add_argument("--limit", type=int, default=settings.market_history_limit)
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--period")
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument(
        "--provider",
        choices=["moomoo", "yahoo", "csv"],
        default=settings.market_data_provider,
    )
    parser.add_argument("--csv-dir", default="data/csv")
    args = parser.parse_args()

    period = args.period or (
        settings.market_history_period
        if args.backfill
        else settings.market_daily_sync_period
    )
    with get_connection() as conn:
        apply_schema_migrations(conn)
        targets = select_history_targets(
            conn,
            limit=args.limit,
            tickers=args.ticker or (),
            all_active=args.all_active,
            minimum_final_rows=(
                settings.market_history_minimum_rows if args.backfill else None
            ),
        )

    if args.provider == "moomoo":
        ensure_opend_running(
            settings.moomoo_host,
            settings.moomoo_port,
            settings.moomoo_opend_path,
            settings.moomoo_opend_start_timeout_seconds,
        )
        provider = MoomooOpenDProvider(
            host=settings.moomoo_host,
            port=settings.moomoo_port,
            market=settings.moomoo_market,
            adjustment=settings.moomoo_adjustment,
            request_interval_seconds=settings.moomoo_request_interval_seconds,
        )
        data_source = f"moomoo-opend-{settings.moomoo_adjustment}"
        adjusted = settings.moomoo_adjustment != "none"
    elif args.provider == "yahoo":
        provider = YahooFinanceProvider()
        data_source = "yahoo"
        adjusted = True
    else:
        provider = CsvProvider(ROOT / args.csv_dir)
        data_source = "csv"
        adjusted = True

    provider_context = (
        provider if isinstance(provider, MoomooOpenDProvider)
        else nullcontext(provider)
    )
    with provider_context:
        with get_connection() as conn:
            result = sync_daily_history(
                conn,
                provider,
                targets,
                period=period,
                as_of=args.as_of,
                data_source=data_source,
                adjusted=adjusted,
                minimum_rows=settings.market_history_minimum_rows,
            )
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    if result.failed == result.requested and result.requested:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
