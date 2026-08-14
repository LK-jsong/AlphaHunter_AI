from __future__ import annotations

import sqlite3
from pathlib import Path

from app.sec_operations import sec_financial_status, sec_readiness, select_sec_stocks


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app/schema.sql").read_text(encoding="utf-8"))
    return conn


def test_sec_readiness_rejects_placeholders_and_accepts_named_contact():
    assert not sec_readiness("AlphaHunterAI your-email@example.com").configured
    assert not sec_readiness("person@company.test").configured
    ready = sec_readiness("AlphaHunterAI Operations person@company.test")
    assert ready.configured
    assert ready.status == "READY"


def test_select_sec_stocks_uses_net_score_order_and_limit():
    conn = connection()
    for index, (ticker, score) in enumerate(
        (("LOW", 10), ("HIGH", 90), ("MID", 50)), start=1
    ):
        stock_id = conn.execute(
            "INSERT INTO stock_master(ticker,company_name,cik) VALUES(?,?,?)",
            (ticker, ticker, str(index).zfill(10)),
        ).lastrowid
        conn.execute(
            """INSERT INTO scan_target(
                stock_id,added_date,last_qualified_date,reference_trade_date,
                reference_price,reference_dollar_volume
            ) VALUES(?,'2026-08-01','2026-08-01','2026-07-31',10,1000)""",
            (stock_id,),
        )
        conn.execute(
            """INSERT INTO score_daily(
                stock_id,score_date,alpha_score,risk_score,net_score,rating
            ) VALUES(?,'2026-08-01',50,10,?,'WATCH')""",
            (stock_id, score),
        )

    rows = select_sec_stocks(conn, scan_targets=True, max_stocks=2)
    assert [row["ticker"] for row in rows] == ["HIGH", "MID"]


def test_sec_financial_status_reports_coverage_without_credentials():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker,company_name) VALUES('AAA','A')"
    ).lastrowid
    conn.execute(
        """INSERT INTO scan_target(
            stock_id,added_date,last_qualified_date,reference_trade_date,
            reference_price,reference_dollar_volume
        ) VALUES(?,'2026-08-01','2026-08-01','2026-07-31',10,1000)""",
        (stock_id,),
    )
    result = sec_financial_status(
        conn, "AlphaHunterAI your-email@example.com", 50
    )
    assert result["readiness"]["status"] == "NEEDS_CONFIGURATION"
    assert result["stock_master"]["selected"] == 1
    assert result["selected_coverage"]["with_filings"] == 0
