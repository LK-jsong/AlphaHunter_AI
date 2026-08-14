from __future__ import annotations

import sqlite3
from pathlib import Path

from app.knowledge_graph.engine import build_graph
from app.knowledge_graph.query import find_entity, get_neighborhood


ROOT = Path(__file__).resolve().parents[1]


def database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def seed(conn: sqlite3.Connection) -> None:
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker,company_name) VALUES('MRAI','Marpai')"
    ).lastrowid
    document_id = conn.execute(
        """INSERT INTO event_raw_document(
               stock_id,source_type,form_type,accession_no,published_at,available_time,
               title,raw_text
           ) VALUES(?,?,?,?,?,?,?,?)""",
        (stock_id, "SEC", "8-K", "0001", "2026-01-10", "2026-01-10",
         "Material Contract", "contract"),
    ).lastrowid
    conn.execute(
        """INSERT INTO sec_filing(
               stock_id,cik,accession_no,form_type,filing_date,available_time,primary_document
           ) VALUES(?,?,?,?,?,?,?)""",
        (stock_id, "123", "0001", "8-K", "2026-01-10", "2026-01-10", "x.htm"),
    )
    conn.execute(
        """INSERT INTO event_intelligence(
               stock_id,document_id,event_code,category_code,polarity,signed_score,
               confidence,materiality_score,severity,event_time,available_time,title
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (stock_id, document_id, "MATERIAL_CONTRACT", "CATALYST", 1, 7.5,
         0.9, 0.8, "HIGH", "2026-01-10", "2026-01-10", "Material Contract"),
    )
    conn.execute(
        """INSERT INTO event_intelligence(
               stock_id,event_code,category_code,polarity,signed_score,confidence,
               materiality_score,severity,event_time,available_time,title
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (stock_id, "FUTURE_EVENT", "CATALYST", 1, 5, 0.8, 0.7, "MEDIUM",
         "2027-01-10", "2027-01-10", "Future Event"),
    )


def test_build_graph_and_query_company_neighborhood():
    conn = database()
    seed(conn)
    result = build_graph(conn, "2026-12-31")
    assert result.entity_count == 3
    assert result.relation_count == 3
    company = find_entity(conn, "COMPANY", "mrai")
    assert company is not None
    graph = get_neighborhood(conn, company.entity_id, depth=2)
    assert {entity.entity_type for entity in graph.entities} == {"COMPANY", "FILING", "EVENT"}
    assert {relation.relation_type for relation in graph.relations} == {
        "FILED", "HAS_EVENT", "DISCLOSES"
    }
    conn.close()


def test_as_of_filter_blocks_future_information():
    conn = database()
    seed(conn)
    build_graph(conn, "2026-12-31")
    titles = {row[0] for row in conn.execute(
        "SELECT display_name FROM kg_entity WHERE entity_type='EVENT'"
    )}
    assert titles == {"Material Contract"}
    conn.close()


def test_rebuild_is_idempotent_and_depth_is_bounded():
    conn = database()
    seed(conn)
    first = build_graph(conn, "2026-12-31")
    second = build_graph(conn, "2026-12-31")
    assert (first.entity_count, first.relation_count) == (
        second.entity_count, second.relation_count
    )
    company = find_entity(conn, "COMPANY", "MRAI")
    try:
        get_neighborhood(conn, company.entity_id, depth=6)
        assert False, "depth 6 must be rejected"
    except ValueError:
        pass
    conn.close()
