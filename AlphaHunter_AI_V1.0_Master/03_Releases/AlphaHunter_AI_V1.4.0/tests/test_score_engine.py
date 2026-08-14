from datetime import date, timedelta
from pathlib import Path
import sqlite3

from app.score_engine import MODEL_VERSION, recalculate_stock_score


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def add_market_history(conn: sqlite3.Connection, *, float_shares=None) -> int:
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker,float_shares) VALUES('FUSE',?)",
        (float_shares,),
    ).lastrowid
    start = date(2026, 7, 1)
    for offset in range(25):
        day = start + timedelta(days=offset)
        price = 5 + offset * 0.1
        conn.execute(
            """INSERT INTO stock_daily(
                stock_id,trade_date,open,high,low,close,adjusted_close,volume,
                dollar_volume,is_final,data_source
            ) VALUES(?,?,?,?,?,?,?,?,?,1,'test')""",
            (stock_id, day.isoformat(), price, price + .2, price - .2,
             price, price, 100_000 + offset * 10_000,
             price * (100_000 + offset * 10_000)),
        )
    return stock_id


def test_unavailable_feeds_are_excluded_instead_of_scored_as_zero():
    conn = connection()
    stock_id = add_market_history(conn)

    result = recalculate_stock_score(conn, stock_id, "2026-07-25")

    assert result is not None
    assert result.alpha_score > 0
    assert result.alpha_coverage == 35.0
    assert result.risk_coverage == 20.0
    row = conn.execute(
        "SELECT * FROM score_daily WHERE stock_id=?", (stock_id,)
    ).fetchone()
    assert row["model_version"] == MODEL_VERSION
    unavailable = conn.execute(
        """SELECT raw_value FROM score_component
           WHERE stock_id=? AND component_name='SOCIAL'""",
        (stock_id,),
    ).fetchone()
    assert unavailable["raw_value"] is None


def test_real_event_news_float_and_financial_inputs_are_fused_with_reasons():
    conn = connection()
    stock_id = add_market_history(conn, float_shares=2_000_000)
    conn.execute(
        """INSERT INTO news_item(
            stock_id,published_at,headline,dedupe_hash,sentiment,relevance_score
        ) VALUES(?,'2026-07-25T10:00:00Z','contract','n1',0.8,1.0)""",
        (stock_id,),
    )
    conn.execute(
        """INSERT INTO event_intelligence(
            stock_id,event_code,category_code,polarity,signed_score,confidence,
            materiality_score,severity,event_time,available_time,title
        ) VALUES(?,'MAJOR_CONTRACT','BUSINESS',1,80,0.9,80,'HIGH',
                 '2026-07-25','2026-07-25T10:00:00Z','contract')""",
        (stock_id,),
    )
    conn.execute(
        """INSERT INTO financial_analysis(
            stock_id,analysis_date,as_of_date,growth_score,quality_score,
            balance_score,fundamental_score,cash_risk,dilution_risk,
            financial_risk_score,rating
        ) VALUES(?,'2026-07-25','2026-07-25',70,65,60,68,30,20,26,'HEALTHY')""",
        (stock_id,),
    )

    result = recalculate_stock_score(conn, stock_id, "2026-07-25")

    assert result is not None
    assert result.alpha_coverage == 82.0
    assert result.risk_coverage == 75.0
    assert conn.execute(
        "SELECT COUNT(*) FROM score_component WHERE stock_id=? AND model_version=?",
        (stock_id, MODEL_VERSION),
    ).fetchone()[0] == 14
    explanation = conn.execute(
        """SELECT explanation FROM score_component
           WHERE stock_id=? AND component_name='NEWS'""", (stock_id,)
    ).fetchone()[0]
    assert "重要ニュース1件" in explanation


def test_snapshot_volume_is_used_when_final_history_is_short():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker) VALUES('NEW')"
    ).lastrowid
    conn.execute(
        """INSERT INTO market_snapshot(
            stock_id,snapshot_time,quote_date,price,dollar_volume,volume_ratio,data_source
        ) VALUES(?,'2026-07-25T12:00:00Z','2026-07-25',5,2000000,2,'test')""",
        (stock_id,),
    )

    result = recalculate_stock_score(conn, stock_id, "2026-07-25")

    assert result is not None
    assert result.alpha_coverage == 20.0
    score = conn.execute(
        "SELECT volume_score,technical_score FROM score_daily WHERE stock_id=?",
        (stock_id,),
    ).fetchone()
    assert score["volume_score"] == 60
    assert score["technical_score"] == 0
