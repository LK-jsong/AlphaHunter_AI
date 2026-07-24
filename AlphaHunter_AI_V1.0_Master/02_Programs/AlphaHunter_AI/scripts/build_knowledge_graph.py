from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.knowledge_graph.engine import build_graph


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the AlphaHunter knowledge graph.")
    parser.add_argument(
        "--as-of",
        help="Include only information available at or before this ISO date/time.",
    )
    args = parser.parse_args()
    with get_connection() as conn:
        result = build_graph(conn, args.as_of)
    print(
        f"Knowledge graph build {result.build_run_id} completed: "
        f"entities={result.entity_count}, relations={result.relation_count}, "
        f"as_of={result.as_of_time}"
    )


if __name__ == "__main__":
    main()
