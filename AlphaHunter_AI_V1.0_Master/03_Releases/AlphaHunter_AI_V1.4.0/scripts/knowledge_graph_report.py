from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.knowledge_graph.query import find_entity, get_neighborhood


def main() -> None:
    parser = argparse.ArgumentParser(description="Show a company knowledge-graph neighborhood.")
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--depth", type=int, default=1, choices=range(0, 6))
    parser.add_argument("--relation", action="append", dest="relations")
    args = parser.parse_args()
    with get_connection() as conn:
        company = find_entity(conn, "COMPANY", args.ticker)
        if company is None:
            raise SystemExit(
                f"Company {args.ticker.upper()} is not in the graph. "
                "Run scripts/build_knowledge_graph.py first."
            )
        graph = get_neighborhood(
            conn, company.entity_id, depth=args.depth,
            relation_types=set(args.relations) if args.relations else None,
        )
    names = {entity.entity_id: entity for entity in graph.entities}
    print(f"{graph.root.display_name} [{graph.root.natural_key}]")
    print(f"entities={len(graph.entities)} relations={len(graph.relations)}")
    for relation in graph.relations:
        source = names[relation.source_entity_id]
        target = names[relation.target_entity_id]
        print(
            f"  {source.display_name} -[{relation.relation_type}]-> "
            f"{target.display_name} (weight={relation.weight:.3f})"
        )


if __name__ == "__main__":
    main()
