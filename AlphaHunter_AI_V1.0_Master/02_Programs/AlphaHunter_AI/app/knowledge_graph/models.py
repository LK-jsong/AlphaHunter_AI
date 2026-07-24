from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class GraphBuildResult:
    build_run_id: int
    as_of_time: str
    entity_count: int
    relation_count: int


@dataclass(frozen=True)
class GraphEntity:
    entity_id: int
    entity_type: str
    natural_key: str
    display_name: str
    attributes: dict[str, Any]


@dataclass(frozen=True)
class GraphRelation:
    relation_id: int
    relation_type: str
    source_entity_id: int
    target_entity_id: int
    weight: float
    valid_from: str | None
    attributes: dict[str, Any]


@dataclass(frozen=True)
class GraphNeighborhood:
    root: GraphEntity
    entities: list[GraphEntity]
    relations: list[GraphRelation]
