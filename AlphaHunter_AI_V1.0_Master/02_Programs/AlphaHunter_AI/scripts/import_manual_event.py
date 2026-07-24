from pathlib import Path
import argparse
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import a manually verified corporate event.")
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--event-time", required=True, help="ISO datetime")
    parser.add_argument("--available-time", required=True, help="When public investors could access it")
    parser.add_argument("--event-type", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--summary", default="")
    parser.add_argument("--source-name", default="manual")
    parser.add_argument("--source-url", default="")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    with get_connection() as conn:
        stock = conn.execute(
            "SELECT stock_id FROM stock_master WHERE ticker = ?",
            (args.ticker.upper(),),
        ).fetchone()
        if not stock:
            raise SystemExit(f"Ticker not found: {args.ticker}")

        conn.execute(
            """
            INSERT INTO corporate_event (
                stock_id, event_time, available_time, event_type,
                title, summary, source_name, source_url, is_verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                stock["stock_id"], args.event_time, args.available_time,
                args.event_type, args.title, args.summary,
                args.source_name, args.source_url,
            ),
        )
    print("Event imported.")


if __name__ == "__main__":
    main()
