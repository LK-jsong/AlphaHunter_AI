from pathlib import Path
import sqlite3

from app.extreme_move import (
    assess_extreme_move_risk,
    backtest_extreme_move_alerts,
    generate_extreme_move_alerts,
)


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def seed_stock(conn: sqlite3.Connection, ticker: str = "MOVE") -> int:
    stock_id = conn.execute(
        """
        INSERT INTO stock_master(ticker, company_name, market_cap_usd)
        VALUES(?, ?, 5000000)
        """,
        (ticker, ticker),
    ).lastrowid
    conn.execute(
        """
        INSERT INTO score_daily(stock_id, score_date, alpha_score, risk_score)
        VALUES(?, '2026-07-28', 55, 30)
        """,
        (stock_id,),
    )
    return stock_id


def test_extreme_move_alert_separates_risk_from_upside_and_saves_signal():
    conn = connection()
    stock_id = seed_stock(conn)
    conn.execute(
        """
        INSERT INTO scan_target(
            stock_id, added_date, last_qualified_date,
            reference_trade_date, reference_price
        ) VALUES(?, '2026-07-28', '2026-07-28', '2026-07-28', 16)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO market_snapshot(
            stock_id, snapshot_time, quote_date, price, previous_close,
            dollar_volume, volume_ratio, data_source
        ) VALUES(?, '2026-07-28T20:00:00+00:00', '2026-07-28',
                 16, 10, 10000000, 5, 'test')
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO corporate_event(
            stock_id, event_time, available_time, event_type, title
        ) VALUES(?, '2026-07-25T18:00:00+00:00',
                 '2026-07-25T18:00:00+00:00', 'REVERSE_SPLIT', 'Split')
        """,
        (stock_id,),
    )

    alert = generate_extreme_move_alerts(
        conn, "2026-07-28", as_of_time="2026-07-28T20:00:00+00:00"
    )[0]

    assert alert.risk_level == "HIGH"
    assert alert.risk_score >= 70
    assert alert.upside_score == 55
    assert alert.direction_label == "NEUTRAL"
    assert conn.execute(
        "SELECT signal_type FROM signal_history"
    ).fetchone()[0] == "EXTREME_MOVE_RISK"


def test_extreme_move_assessment_excludes_future_publications():
    conn = connection()
    stock_id = seed_stock(conn)
    conn.execute(
        """
        INSERT INTO news_item(
            stock_id, published_at, headline, dedupe_hash, sentiment
        ) VALUES(?, '2026-07-29T12:00:00+00:00', 'Future news', 'future', 1)
        """,
        (stock_id,),
    )

    alert = assess_extreme_move_risk(
        conn,
        stock_id,
        "2026-07-28",
        as_of_time="2026-07-28T23:59:59+00:00",
    )

    assert alert.upside_score == 55
    assert not any("公開材料" in factor for factor in alert.factors)


def test_extreme_move_backtest_uses_next_trading_row_and_point_in_time_events():
    conn = connection()
    stock_id = seed_stock(conn)
    conn.executemany(
        """
        INSERT INTO stock_daily(
            stock_id, trade_date, close, adjusted_close, volume, is_final
        ) VALUES(?,?,?,?,1000,1)
        """,
        [
            (stock_id, "2026-07-28", 10, 10),
            (stock_id, "2026-07-29", 20, 20),
        ],
    )
    conn.execute(
        """
        INSERT INTO corporate_event(
            stock_id, event_time, available_time, event_type, title
        ) VALUES(?, '2026-07-28T12:00:00+00:00',
                 '2026-07-28T12:00:00+00:00', 'REVERSE_SPLIT', 'Split')
        """,
        (stock_id,),
    )

    result = backtest_extreme_move_alerts(
        conn, "2026-07-28", "2026-07-28", alert_threshold=40
    )

    assert result["samples"] == 1
    assert result["alerts"] == 1
    assert result["actual_extreme_moves"] == 1
    assert result["true_positives"] == 1


def test_high_risk_alert_without_score_can_still_create_signal():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, market_cap_usd) VALUES('NOSCORE', 50000000)"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO scan_target(
            stock_id, added_date, last_qualified_date,
            reference_trade_date, reference_price
        ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', 4)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO market_snapshot(
            stock_id, snapshot_time, quote_date, price,
            previous_close, volume_ratio, data_source
        ) VALUES(?, '2026-07-25T20:00:00+00:00', '2026-07-25', 8, 4, 12, 'test')
        """,
        (stock_id,),
    )

    conn.execute(
        """
        INSERT INTO corporate_event(
            stock_id, event_time, available_time, event_type, title
        ) VALUES(?, '2026-07-25T18:00:00+00:00',
                 '2026-07-25T18:00:00+00:00', 'REVERSE_SPLIT', 'Split')
        """,
        (stock_id,),
    )

    alerts = generate_extreme_move_alerts(
        conn, "2026-07-25", as_of_time="2026-07-25T21:00:00+00:00"
    )

    assert alerts[0].risk_level == "HIGH"
    assert conn.execute(
        "SELECT score_date FROM signal_history WHERE stock_id=?", (stock_id,)
    ).fetchone()[0] is None
