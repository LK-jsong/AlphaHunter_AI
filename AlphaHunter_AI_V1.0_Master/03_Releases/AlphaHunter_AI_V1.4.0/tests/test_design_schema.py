from __future__ import annotations

import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_design_compatibility_tables_are_created():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))

    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }

    assert {
        "data_source",
        "news_item",
        "stock_feature_daily",
        "score_component",
        "signal_history",
        "signal_outcome_horizon",
        "signal_validation_summary",
        "case_master",
        "case_event",
        "job_run",
        "pipeline_run",
        "data_quality_issue",
        "scan_target",
        "scan_target_change",
        "scan_run",
        "scan_run_result",
    }.issubset(tables)
    job_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(job_run)")
    }
    assert {"pipeline_run_id", "stage_name", "stage_order", "attempt_no"}.issubset(job_columns)
    for table in ("scan_target", "scan_target_change", "scan_run", "scan_run_result"):
        columns = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
        }
        assert "scan_datetime" in columns
        if table == "scan_run_result":
            assert {
                "industry", "previous_close", "price_change", "price_change_pct",
                "extreme_move_risk_score", "extreme_move_risk_level",
                "upside_score", "direction_label", "predicted_for_date",
                "extreme_move_factors_json",
            }.issubset(columns)


def test_score_component_links_to_existing_score():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))

    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name) VALUES('TST','Test Co')"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO score_daily(stock_id, score_date, alpha_score, risk_score, net_score, rating)
        VALUES(?, '2026-07-24', 50, 20, 41, 'IGNORE')
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_component(
            stock_id, score_date, model_version, component_name, weight, points
        ) VALUES(?, '2026-07-24', 'rule-test', 'VOLUME', 0.2, 10)
        """,
        (stock_id,),
    )

    assert conn.execute("SELECT COUNT(*) FROM score_component").fetchone()[0] == 1
