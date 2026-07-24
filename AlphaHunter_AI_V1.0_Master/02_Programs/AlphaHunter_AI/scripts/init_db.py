from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection


def main() -> None:
    schema_path = ROOT / "app" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")
    with get_connection() as conn:
        conn.executescript(schema)
    print("Database initialized successfully.")


if __name__ == "__main__":
    main()
