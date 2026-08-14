from __future__ import annotations

import json
from collections import deque

from app.knowledge_graph.models import GraphEntity, GraphNeighborhood, GraphRelation


def _entity(row) -> GraphEntity:
    return GraphEntity(int(row["kg_entity_id"]), row["entity_type"], row["natural_key"],
                       row["display_name"], json.loads(row["attributes_json"]))


def _relation(row) -> GraphRelation:
    return GraphRelation(int(row["kg_relation_id"]), row["relation_type"],
                         int(row["source_entity_id"]), int(row["target_entity_id"]),
                         float(row["weight"]), row["valid_from"],
                         json.loads(row["attributes_json"]))


def find_entity(conn, entity_type: str, natural_key: str) -> GraphEntity | None:
    entity_type = entity_type.upper()
    if entity_type == "COMPANY":
        natural_key = natural_key.upper()
    row = conn.execute(
        "SELECT * FROM kg_entity WHERE entity_type=? AND natural_key=?",
        (entity_type, natural_key),
    ).fetchone()
    return _entity(row) if row else None


def get_neighborhood(conn, root_entity_id: int, *, depth: int = 1,
                     relation_types: set[str] | None = None) -> GraphNeighborhood:
    if depth < 0 or depth > 5:
        raise ValueError("depth must be between 0 and 5")
    root_row = conn.execute(
        "SELECT * FROM kg_entity WHERE kg_entity_id=?", (root_entity_id,)
    ).fetchone()
    if root_row is None:
        raise LookupError(f"graph entity not found: {root_entity_id}")
    visited = {root_entity_id}
    queue = deque([(root_entity_id, 0)])
    relations: dict[int, GraphRelation] = {}
    while queue:
        entity_id, current_depth = queue.popleft()
        if current_depth >= depth:
            continue
        params: list[object] = [entity_id, entity_id]
        sql = "SELECT * FROM kg_relation WHERE (source_entity_id=? OR target_entity_id=?)"
        if relation_types:
            allowed = sorted(item.upper() for item in relation_types)
            sql += f" AND relation_type IN ({','.join('?' for _ in allowed)})"
            params.extend(allowed)
        sql += " ORDER BY kg_relation_id"
        for row in conn.execute(sql, params):
            relation = _relation(row)
            relations[relation.relation_id] = relation
            other = (relation.target_entity_id if relation.source_entity_id == entity_id
                     else relation.source_entity_id)
            if other not in visited:
                visited.add(other)
                queue.append((other, current_depth + 1))
    placeholders = ",".join("?" for _ in visited)
    rows = conn.execute(
        f"SELECT * FROM kg_entity WHERE kg_entity_id IN ({placeholders}) ORDER BY kg_entity_id",
        sorted(visited),
    ).fetchall()
    return GraphNeighborhood(_entity(root_row), [_entity(row) for row in rows],
                             list(relations.values()))
