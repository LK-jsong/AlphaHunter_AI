from __future__ import annotations

from datetime import datetime, timezone

from app.knowledge_graph.builder import (
    _build_companies,
    _build_events,
    _build_filings,
    _entity,
    _relation,
    _table_exists,
    ensure_schema,
)
from app.knowledge_graph.models import GraphBuildResult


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


def _build_insiders(conn, companies: dict[int, int], as_of_time: str) -> None:
    if not _table_exists(conn, "sec_form4_transaction"):
        return
    rows = conn.execute(
        """SELECT t.*,f.available_time FROM sec_form4_transaction t
           JOIN sec_filing f ON f.sec_filing_id=t.sec_filing_id
           WHERE datetime(f.available_time)<=datetime(?) ORDER BY t.sec_transaction_id""",
        (as_of_time,),
    )
    for row in rows:
        company_id = companies.get(int(row["stock_id"]))
        owner = (row["owner_name"] or "").strip()
        if company_id is None or not owner:
            continue
        person_id = _entity(
            conn, "PERSON", owner.casefold(), owner, {"owner_role": row["owner_role"]},
            "sec_form4_transaction", row["sec_transaction_id"],
        )
        _relation(conn, f"insider-company:{person_id}:{company_id}", person_id, company_id,
                  "INSIDER_OF", attributes={"role": row["owner_role"]},
                  source_table="sec_form4_transaction", source_row_id=row["sec_transaction_id"])
        _relation(
            conn, f"transaction:{row['sec_transaction_id']}", person_id, company_id,
            "TRANSACTED", valid_from=row["available_time"],
            weight=abs(float(row["transaction_value"] or 0)),
            attributes={"transaction_code": row["transaction_code"], "shares": row["shares"],
                        "price": row["price"], "transaction_value": row["transaction_value"]},
            source_table="sec_form4_transaction", source_row_id=row["sec_transaction_id"],
        )


def _build_cases(conn, companies: dict[int, int], as_of_time: str) -> None:
    if not _table_exists(conn, "case_snapshot"):
        return
    rows = conn.execute(
        "SELECT * FROM case_snapshot WHERE date(anchor_date)<=date(?) ORDER BY case_snapshot_id",
        (as_of_time,),
    )
    for row in rows:
        company_id = companies.get(int(row["stock_id"]))
        if company_id is None:
            continue
        case_id = _entity(
            conn, "CASE", f"case:{row['case_snapshot_id']}", row["case_name"],
            {"anchor_date": row["anchor_date"], "case_type": row["case_type"],
             "thesis": row["thesis"], "feature_coverage": row["feature_coverage"]},
            "case_snapshot", row["case_snapshot_id"],
        )
        _relation(conn, f"case-company:{row['case_snapshot_id']}", case_id, company_id,
                  "ABOUT", valid_from=row["anchor_date"], source_table="case_snapshot",
                  source_row_id=row["case_snapshot_id"])


def _build_similarities(conn, companies: dict[int, int], as_of_time: str) -> None:
    if not _table_exists(conn, "similarity_match"):
        return
    rows = conn.execute(
        """SELECT sr.stock_id,sr.as_of_date,sm.rank_no,sm.total_similarity,
                  sm.explanation,cs.stock_id AS case_stock_id,sm.similarity_run_id,
                  sm.case_snapshot_id
           FROM similarity_match sm
           JOIN similarity_run sr ON sr.similarity_run_id=sm.similarity_run_id
           JOIN case_snapshot cs ON cs.case_snapshot_id=sm.case_snapshot_id
           WHERE date(sr.as_of_date)<=date(?)""", (as_of_time,),
    )
    for row in rows:
        source = companies.get(int(row["stock_id"]))
        target = companies.get(int(row["case_stock_id"]))
        if source is None or target is None:
            continue
        _relation(
            conn, f"similarity:{row['similarity_run_id']}:{row['case_snapshot_id']}",
            source, target, "SIMILAR_TO", weight=float(row["total_similarity"]) / 100.0,
            valid_from=row["as_of_date"],
            attributes={"rank": row["rank_no"], "total_similarity": row["total_similarity"],
                        "explanation": row["explanation"]},
            source_table="similarity_match",
            source_row_id=f"{row['similarity_run_id']}:{row['case_snapshot_id']}",
        )
