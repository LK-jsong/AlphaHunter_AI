from pathlib import Path
import sys
from datetime import date

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection


def main() -> None:
    score_date = date.today().isoformat()
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                sm.ticker,
                sm.company_name,
                sm.security_type,
                sd.alpha_score,
                sd.risk_score,
                sd.net_score,
                sd.rating,
                sd.explanation
            FROM score_daily sd
            JOIN stock_master sm ON sm.stock_id = sd.stock_id
            WHERE sd.score_date = ?
            ORDER BY sd.net_score DESC
            LIMIT ?
            """,
            (score_date, settings.top_n),
        ).fetchall()

    print(f"AlphaHunter AI Daily Scan - {score_date}")
    print("=" * 72)
    if not rows:
        print("No scores found. Run seed_demo.py or import market data first.")
        return

    for rank, row in enumerate(rows, start=1):
        print(
            f"{rank:>2}. {row['ticker']:<7} "
            f"Alpha {row['alpha_score']:>6.2f} | "
            f"Risk {row['risk_score']:>6.2f} | "
            f"Net {row['net_score']:>6.2f} | "
            f"{row['rating']}"
        )


if __name__ == "__main__":
    main()
