"""Stable builder API; implementation is split to avoid circular dependencies."""

from app.knowledge_graph._core import (
    _build_companies,
    _build_events,
    _build_filings,
    _entity,
    _relation,
    _table_exists,
    ensure_schema,
)


def build_graph(conn, as_of_time: str | None = None):
    from app.knowledge_graph.engine import build_graph as implementation
    return implementation(conn, as_of_time)


__all__ = ["build_graph"]
