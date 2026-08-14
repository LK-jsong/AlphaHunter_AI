from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.schema_migrations import apply_schema_migrations


DATA_SOURCES = [
    ("SEC_EDGAR", "filing", "https://www.sec.gov", "SEC", "FREE", "Identify with SEC_USER_AGENT; keep request rate modest."),
    ("MOOMOO_OPEND", "market", "127.0.0.1:11111", "moomoo", "ACCOUNT", "Daily candles through the local OpenD gateway; subject to quote permissions and historical quota."),
    ("EODHD", "market", "https://eodhd.com/api", "EODHD", "PAID", "ETF profiles and Japanese ETF daily history; subject to the configured API plan and limits."),
    ("YAHOO_FINANCE", "market", "https://finance.yahoo.com", "Yahoo", "FREE", "Research use only; prefer CSV for reproducible tests."),
    ("CSV_LOCAL", "market", "data/csv", "Local", "FREE", "Deterministic local sample data."),
    ("MANUAL_RESEARCH", "event", None, "Manual", "FREE", "Hand-curated cases and events."),
]


def seed_reference_data(conn) -> None:
    conn.executemany(
        """
        INSERT INTO data_source(
            source_name, source_kind, base_url, vendor, cost_tier, rate_limit_note
        ) VALUES(?,?,?,?,?,?)
        ON CONFLICT(source_name) DO UPDATE SET
            source_kind=excluded.source_kind,
            base_url=excluded.base_url,
            vendor=excluded.vendor,
            cost_tier=excluded.cost_tier,
            rate_limit_note=excluded.rate_limit_note,
            updated_at=CURRENT_TIMESTAMP
        """,
        DATA_SOURCES,
    )


def main() -> None:
    schema_path = ROOT / "app" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema)
        apply_schema_migrations(conn)
        seed_reference_data(conn)
    print("Database initialized successfully.")


if __name__ == "__main__":
    main()
