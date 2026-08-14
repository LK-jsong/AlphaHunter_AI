from __future__ import annotations

from argparse import Namespace
import sqlite3
from pathlib import Path

from scripts.run_daily_scan import save_trade_signals


ROOT = Path(__file__).resolve().parents[1]


def test_same_day_rescan_supersedes_stale_signals_and_updates_current():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript((ROOT / "app/schema.sql").read_text(encoding="utf-8"))
    first_id = conn.execute(
        "INSERT INTO stock_master(ticker,company_name) VALUES('AAA','A')"
    ).lastrowid
    second_id = conn.execute(
        "INSERT INTO stock_master(ticker,company_name) VALUES('BBB','B')"
    ).lastrowid
    args = Namespace(as_of="2026-08-01", min_alpha=0, max_risk=100, min_net=0)

    base = {
        "rating": "WATCH", "alpha_score": 50, "risk_score": 20,
        "score_date": "2026-08-01", "market_date": "2026-07-31",
    }
    assert save_trade_signals(conn, [{**base, "stock_id": first_id}], args) == 1
    assert save_trade_signals(
        conn, [{**base, "stock_id": second_id, "alpha_score": 60}], args
    ) == 1

    statuses = {
        row["stock_id"]: row["status"]
        for row in conn.execute("SELECT stock_id,status FROM trade_signal")
    }
    assert statuses == {first_id: "SUPERSEDED", second_id: "OPEN"}
    assert save_trade_signals(
        conn, [{**base, "stock_id": second_id, "alpha_score": 70}], args
    ) == 0
    assert conn.execute(
        "SELECT alpha_score FROM trade_signal WHERE stock_id=?", (second_id,)
    ).fetchone()[0] == 70
