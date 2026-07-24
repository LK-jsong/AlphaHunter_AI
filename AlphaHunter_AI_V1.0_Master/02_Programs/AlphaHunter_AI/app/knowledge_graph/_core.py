from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.knowledge_graph.models import GraphBuildResult


def ensure_schema(conn) -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _entity(conn, entity_type: str, natural_key: str, display_name: str,
            attributes: dict[str, Any], source_table: str, source_id: str | int) -> int:
    conn.execute(
        """INSERT INTO kg_entity(
               entity_type,natural_key,display_name,attributes_json,source_table,source_id
           ) VALUES(?,?,?,?,?,?)
           ON CONFLICT(entity_type,natural_key) DO UPDATE SET
               display_name=excluded.display_name,
               attributes_json=excluded.attributes_json,
               source_table=excluded.source_table,
               source_id=excluded.source_id,
               updated_at=CURRENT_TIMESTAMP""",
        (entity_type, natural_key, display_name, _json(attributes), source_table, str(source_id)),
    )
    row = conn.execute(
        "SELECT kg_entity_id FROM kg_entity WHERE entity_type=? AND natural_key=?",
        (entity_type, natural_key),
    ).fetchone()
    return int(row[0])


def _relation(conn, relation_key: str, source_id: int, target_id: int,
              relation_type: str, *, weight: float = 1.0,
              valid_from: str | None = None,
              attributes: dict[str, Any] | None = None,
              source_table: str | None = None,
              source_row_id: str | int | None = None) -> None:
    conn.execute(
        """INSERT INTO kg_relation(
               relation_key,source_entity_id,target_entity_id,relation_type,
               weight,valid_from,attributes_json,source_table,source_id
           ) VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(relation_key) DO UPDATE SET
               source_entity_id=excluded.source_entity_id,
               target_entity_id=excluded.target_entity_id,
               relation_type=excluded.relation_type,
               weight=excluded.weight,
               valid_from=excluded.valid_from,
               attributes_json=excluded.attributes_json,
               source_table=excluded.source_table,
               source_id=excluded.source_id""",
        (relation_key, source_id, target_id, relation_type, weight, valid_from,
         _json(attributes or {}), source_table,
         None if source_row_id is None else str(source_row_id)),
    )


def _table_exists(conn, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def build_graph(conn, as_of_time: str | None = None) -> GraphBuildResult:
    """Rebuild the derived graph using only information available by as_of_time."""
    ensure_schema(conn)
    as_of_time = as_of_time or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    run_id = int(conn.execute(
        "INSERT INTO kg_build_run(as_of_time) VALUES(?)", (as_of_time,)
    ).lastrowid)
    try:
        conn.execute("DELETE FROM kg_relation")
        conn.execute("DELETE FROM kg_entity")
        companies = _build_companies(conn)
        filings = _build_filings(conn, companies, as_of_time)
        _build_events(conn, companies, filings, as_of_time)
        _build_insiders(conn, companies, as_of_time)
        _build_cases(conn, companies, as_of_time)
        _build_similarities(conn, companies, as_of_time)
        entity_count = int(conn.execute("SELECT COUNT(*) FROM kg_entity").fetchone()[0])
        relation_count = int(conn.execute("SELECT COUNT(*) FROM kg_relation").fetchone()[0])
        conn.execute(
            """UPDATE kg_build_run SET status='COMPLETED',entity_count=?,relation_count=?,
                      completed_at=CURRENT_TIMESTAMP WHERE kg_build_run_id=?""",
            (entity_count, relation_count, run_id),
        )
        return GraphBuildResult(run_id, as_of_time, entity_count, relation_count)
    except Exception as exc:
        conn.execute(
            "UPDATE kg_build_run SET status='FAILED',error_message=? WHERE kg_build_run_id=?",
            (str(exc), run_id),
        )
        raise


def _build_companies(conn) -> dict[int, int]:
    companies = {}
    for row in conn.execute("SELECT * FROM stock_master ORDER BY stock_id"):
        attrs = {key: row[key] for key in
                 ("ticker", "company_name", "exchange", "sector", "industry", "cik")}
        attrs["is_active"] = bool(row["is_active"])
        companies[int(row["stock_id"])] = _entity(
            conn, "COMPANY", row["ticker"].upper(), row["company_name"] or row["ticker"],
            attrs, "stock_master", row["stock_id"],
        )
    return companies


def _build_filings(conn, companies: dict[int, int], as_of_time: str) -> dict[int, int]:
    result = {}
    if not _table_exists(conn, "sec_filing"):
        return result
    rows = conn.execute(
        "SELECT * FROM sec_filing WHERE datetime(available_time)<=datetime(?) ORDER BY sec_filing_id",
        (as_of_time,),
    )
    for row in rows:
        company_id = companies.get(int(row["stock_id"]))
        if company_id is None:
            continue
        filing_id = _entity(
            conn, "FILING", row["accession_no"], f"{row['form_type']} {row['filing_date']}",
            {"form_type": row["form_type"], "filing_date": row["filing_date"],
             "report_date": row["report_date"], "archive_url": row["archive_url"]},
            "sec_filing", row["sec_filing_id"],
        )
        result[int(row["sec_filing_id"])] = filing_id
        _relation(conn, f"company-filed:{row['sec_filing_id']}", company_id, filing_id,
                  "FILED", valid_from=row["available_time"], source_table="sec_filing",
                  source_row_id=row["sec_filing_id"])
    return result


def _build_events(conn, companies: dict[int, int], filings: dict[int, int],
                  as_of_time: str) -> None:
    if not _table_exists(conn, "event_intelligence"):
        return
    rows = conn.execute(
        """SELECT ei.*,sf.sec_filing_id
           FROM event_intelligence ei
           LEFT JOIN event_raw_document erd ON erd.document_id=ei.document_id
           LEFT JOIN sec_filing sf ON sf.accession_no=erd.accession_no
           WHERE datetime(ei.available_time)<=datetime(?) ORDER BY ei.intelligence_id""",
        (as_of_time,),
    )
    for row in rows:
        company_id = companies.get(int(row["stock_id"]))
        if company_id is None:
            continue
        event_id = _entity(
            conn, "EVENT", f"event:{row['intelligence_id']}", row["title"],
            {"event_code": row["event_code"], "category_code": row["category_code"],
             "signed_score": row["signed_score"], "confidence": row["confidence"],
             "materiality_score": row["materiality_score"], "severity": row["severity"],
             "summary": row["summary"]},
            "event_intelligence", row["intelligence_id"],
        )
        _relation(conn, f"company-event:{row['intelligence_id']}", company_id, event_id,
                  "HAS_EVENT", weight=abs(float(row["signed_score"])),
                  valid_from=row["available_time"], source_table="event_intelligence",
                  source_row_id=row["intelligence_id"])
        filing_id = filings.get(int(row["sec_filing_id"])) if row["sec_filing_id"] else None
        if filing_id:
            _relation(conn, f"filing-event:{row['intelligence_id']}", filing_id, event_id,
                      "DISCLOSES", valid_from=row["available_time"],
                      source_table="event_intelligence", source_row_id=row["intelligence_id"])
