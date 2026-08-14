from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backup import backup_database
from app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a verified SQLite backup.")
    parser.add_argument("--source", type=Path, default=settings.db_path)
    parser.add_argument("--output-dir", type=Path, default=settings.db_backup_dir)
    args = parser.parse_args()
    result = backup_database(args.source, args.output_dir)
    print(json.dumps(result.to_dict(), ensure_ascii=False))


if __name__ == "__main__":
    main()
