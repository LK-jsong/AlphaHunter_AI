from pathlib import Path
import sqlite3

import pandas as pd
import pytest

from app.scan_targets import ScanThresholds
from app.web_dashboard import (
    dashboard_payload,
    external_price_history,
    run_scan,
    scan_targets_payload,
    signals_payload,
    stock_detail_payload,
    validate_thresholds,
)


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def test_dashboard_payload_returns_summary_and_ranked_targets():
    conn = connection()
    first = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('AAA','Alpha Inc','NASDAQ')"
    ).lastrowid
    second = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('BBB','Beta Inc','NYSE')"
    ).lastrowid
    for stock_id, ticker, net in [(first, "AAA", 72), (second, "BBB", 51)]:
        conn.execute(
            """
            INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
            VALUES(?, '2026-07-25', 12, 900000)
            """,
            (stock_id,),
        )
        conn.execute(
            """
            INSERT INTO score_daily(
                stock_id, score_date, alpha_score, risk_score, net_score, rating
            ) VALUES(?, '2026-07-25', ?, 20, ?, 'FOCUS')
            """,
            (stock_id, net + 9, net),
        )
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date, reference_trade_date,
                reference_price, reference_dollar_volume
            ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', 12, 900000)
            """,
            (stock_id,),
        )
        conn.execute(
            """
            INSERT INTO scan_target_change(stock_id, change_date, change_type, reason)
            VALUES(?, '2026-07-25', 'ADDED', 'スキャン閾値を充足')
            """,
            (stock_id,),
        )

    payload = dashboard_payload(conn, "2026-07-25")

    assert payload["summary"] == {
        "targets": 2,
        "added": 2,
        "removed": 0,
        "evaluated": 2,
    }
    assert [row["ticker"] for row in payload["results"]] == ["AAA", "BBB"]
    assert payload["results"][0]["checks"] == {
        "listed": True,
        "warning_free": True,
        "data_current": True,
    }


def test_scan_run_persists_thresholds_and_historical_results():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('HIST','History Inc','NASDAQ')"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, '2026-07-25', 5, 750000)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, alpha_score, risk_score, net_score, rating
        ) VALUES(?, '2026-07-25', 80, 20, 71, 'FOCUS')
        """,
        (stock_id,),
    )
    first_thresholds = ScanThresholds(10)
    first = run_scan(conn, first_thresholds, "2026-07-25")
    first_scan_datetime = conn.execute(
        "SELECT scan_datetime FROM scan_run WHERE run_id=?",
        (first["run_id"],),
    ).fetchone()[0]
    assert first_scan_datetime == first["scan_datetime"]
    assert conn.execute(
        "SELECT scan_datetime FROM scan_run_result WHERE run_id=?",
        (first["run_id"],),
    ).fetchone()[0] == first_scan_datetime

    conn.execute(
        "UPDATE score_daily SET net_score=12 WHERE stock_id=?",
        (stock_id,),
    )
    second = run_scan(
        conn,
        ScanThresholds(20),
        "2026-07-25",
    )

    latest = dashboard_payload(conn, "2026-07-25")
    historical = dashboard_payload(conn, "2026-07-25", first["run_id"])

    assert latest["run_id"] == second["run_id"]
    assert latest["thresholds"]["max_price"] == 20
    assert "min_price" not in latest["thresholds"]
    assert latest["results"][0]["net"] == 12
    assert historical["thresholds"] == {"max_price": 10.0}
    assert historical["results"][0]["net"] == 71
    assert historical["scan_datetime"] == first_scan_datetime
    assert historical["results"][0]["scan_datetime"] == first_scan_datetime
    assert historical["is_historical"] is True
    assert [item["run_id"] for item in historical["history"]] == [
        second["run_id"],
        first["run_id"],
    ]


def test_threshold_validation_rejects_negative_max_price():
    with pytest.raises(ValueError, match="max_price"):
        validate_thresholds({"max_price": -1})

    validated = validate_thresholds({"max_price": ""})
    assert validated.max_price is None


def test_scan_targets_payload_filters_sorts_and_pages_current_targets():
    conn = connection()
    for ticker, name, added, price, net, rating in [
        ("AAA", "Alpha Inc", "2026-07-24", 8, 51, "WATCH"),
        ("BBB", "Beta Inc", "2026-07-25", 6, 72, "FOCUS"),
        ("CCC", "Gamma Labs", "2026-07-25", 4, None, None),
    ]:
        stock_id = conn.execute(
            "INSERT INTO stock_master(ticker, company_name, exchange) VALUES(?,?, 'NASDAQ')",
            (ticker, name),
        ).lastrowid
        conn.execute(
            "INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume) VALUES(?, '2026-07-25', ?, 500000)",
            (stock_id, price),
        )
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date, reference_trade_date,
                reference_price, reference_dollar_volume
            ) VALUES(?, ?, '2026-07-25', '2026-07-25', ?, 500000)
            """,
            (stock_id, added, price),
        )
        if net is not None:
            conn.execute(
                """
                INSERT INTO score_daily(
                    stock_id, score_date, alpha_score, risk_score, net_score, rating
                ) VALUES(?, '2026-07-25', ?, 20, ?, ?)
                """,
                (stock_id, net + 9, net, rating),
            )
    conn.execute(
        """
        INSERT INTO scan_run(
            scan_date, scan_datetime, started_at, completed_at,
            min_price, max_price, min_dollar_volume, min_market_cap,
            max_market_age_days, target_count, added_count, removed_count,
            evaluated_count, status
        ) VALUES(
            '2026-07-25', '2026-07-25T08:00:00+00:00',
            '2026-07-25T08:00:00+00:00', '2026-07-25T08:01:00+00:00',
            0, 10, 0, 0, 0, 3, 2, 0, 2, 'COMPLETED'
        )
        """
    )

    payload = scan_targets_payload(
        conn,
        page=1,
        page_size=1,
        search="a",
        status="NEW",
        sort="net",
        direction="desc",
    )

    assert payload["summary"] == {
        "targets": 3,
        "new": 2,
        "continuing": 1,
        "evaluated": 2,
    }
    assert payload["pagination"] == {
        "page": 1,
        "page_size": 1,
        "total": 2,
        "total_pages": 2,
    }
    assert payload["targets"][0]["ticker"] == "BBB"
    assert payload["targets"][0]["status"] == "NEW"


def test_scan_targets_payload_rejects_invalid_paging_and_sort():
    conn = connection()
    with pytest.raises(ValueError, match="page_size"):
        scan_targets_payload(conn, page_size=101)
    with pytest.raises(ValueError, match="sort"):
        scan_targets_payload(conn, sort="drop table")


def test_scan_targets_payload_default_order_is_net_then_price_then_ticker():
    conn = connection()
    for ticker, price, net in [
        ("ZZZ", 8, 70),
        ("BBB", 5, 70),
        ("AAA", 5, 70),
        ("TOP", 9, 80),
    ]:
        stock_id = conn.execute(
            "INSERT INTO stock_master(ticker, company_name) VALUES(?, ?)",
            (ticker, ticker),
        ).lastrowid
        conn.execute(
            "INSERT INTO stock_daily(stock_id, trade_date, close) VALUES(?, '2026-07-25', ?)",
            (stock_id, price),
        )
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date,
                reference_trade_date, reference_price
            ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', ?)
            """,
            (stock_id, price),
        )
        conn.execute(
            """
            INSERT INTO score_daily(
                stock_id, score_date, alpha_score, risk_score, net_score, rating
            ) VALUES(?, '2026-07-25', ?, 10, ?, 'WATCH')
            """,
            (stock_id, net, net),
        )

    payload = scan_targets_payload(conn)

    assert [row["ticker"] for row in payload["targets"]] == [
        "TOP",
        "AAA",
        "BBB",
        "ZZZ",
    ]
    assert payload["filters"]["sort"] == "net"
    assert payload["filters"]["direction"] == "desc"


def test_signals_payload_combines_history_and_trade_signals():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('SIG','Signal Corp','NASDAQ')"
    ).lastrowid
    conn.execute(
        "INSERT INTO stock_daily(stock_id, trade_date, close) VALUES(?, '2026-07-25', 7.5)",
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, alpha_score, risk_score, net_score,
            rating, explanation, model_version
        ) VALUES(?, '2026-07-25', 80, 20, 71, 'FOCUS', 'Strong setup', 'market-rule-v2')
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO signal_history(
            stock_id, signal_time, trade_date, signal_type, from_rating,
            to_rating, score_date, model_version, entry_reference_price, status
        ) VALUES(
            ?, '2026-07-25T08:00:00+00:00', '2026-07-25',
            'UPGRADE', 'WATCH', 'FOCUS', '2026-07-25',
            'market-rule-v2', 7.5, 'OPEN'
        )
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO trade_signal(
            stock_id, signal_time, signal_type, alpha_score, risk_score,
            trigger_reason, status
        ) VALUES(
            ?, '2026-07-25T09:00:00+00:00', 'SCAN_FOCUS',
            80, 20, 'Daily scan match', 'OPEN'
        )
        """,
        (stock_id,),
    )

    payload = signals_payload(conn)

    assert payload["summary"] == {
        "total": 2,
        "open": 2,
        "positive": 2,
        "risk": 0,
    }
    assert payload["pagination"]["total"] == 2
    assert [row["source"] for row in payload["signals"]] == ["TRADE", "HISTORY"]
    assert payload["signals"][0]["net"] == 71
    assert payload["signals"][1]["from_rating"] == "WATCH"
    assert payload["signal_types"] == ["SCAN_FOCUS", "UPGRADE"]


def test_signals_payload_filters_search_type_status_and_source():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name) VALUES('RISK','Risk Labs')"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO trade_signal(
            stock_id, signal_time, signal_type, trigger_reason, status
        ) VALUES(?, '2026-07-25T09:00:00+00:00', 'SCAN_HIGH_RISK', 'Risk alert', 'OPEN')
        """,
        (stock_id,),
    )

    payload = signals_payload(
        conn,
        search="risk",
        signal_type="SCAN_HIGH_RISK",
        status="OPEN",
        source="TRADE",
    )

    assert payload["pagination"]["total"] == 1
    assert payload["signals"][0]["ticker"] == "RISK"
    assert payload["summary"]["risk"] == 1


def test_signals_payload_rejects_invalid_source_and_sort():
    conn = connection()
    with pytest.raises(ValueError, match="source"):
        signals_payload(conn, source="UNKNOWN")
    with pytest.raises(ValueError, match="sort"):
        signals_payload(conn, sort="drop table")


def test_stock_detail_payload_returns_explanations_and_point_in_time_prices():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name, exchange) VALUES('DETAIL','Detail Corp','NASDAQ')"
    ).lastrowid
    for trade_date, close in [
        ("2026-07-23", 8),
        ("2026-07-24", 10),
        ("2026-07-25", 12),
    ]:
        conn.execute(
            """
            INSERT INTO stock_daily(
                stock_id, trade_date, open, high, low, close, volume, dollar_volume
            ) VALUES(?, ?, ?, ?, ?, ?, 1000, 10000)
            """,
            (stock_id, trade_date, close - 1, close + 1, close - 2, close),
        )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, news_score, event_continuity_score,
            volume_score, float_score, insider_score, technical_score,
            fundamental_score, social_score, option_score,
            alpha_score, risk_score, net_score, rating, explanation, model_version
        ) VALUES(
            ?, '2026-07-24', 50, 50, 80, 60, 45, 70, 55, 45, 40,
            62, 20, 53, 'WATCH', 'Detailed explanation', 'market-rule-v2'
        )
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_component(
            stock_id, score_date, model_version, component_name,
            raw_value, normalized_value, weight, points, explanation
        ) VALUES(
            ?, '2026-07-24', 'market-rule-v2', 'VOLUME',
            2, 80, 0.2, 16, 'Volume expanded versus the baseline.'
        )
        """,
        (stock_id,),
    )

    loader_calls = []

    def external_loader(ticker, as_of, days):
        loader_calls.append((ticker, as_of, days))
        return ([
            {"date": "2026-07-23", "open": 7, "high": 9, "low": 6, "close": 8, "volume": 1000, "dollar_volume": None},
            {"date": "2026-07-24", "open": 9, "high": 11, "low": 8, "close": 10, "volume": 1200, "dollar_volume": None},
        ], {
            "provider": "Test Market API",
            "provider_key": "test",
            "status": "LIVE",
            "cache_hit": False,
            "fetched_at": "2026-07-24T12:00:00+00:00",
            "period": "3mo",
            "error": None,
        })

    payload = stock_detail_payload(
        conn,
        stock_id,
        as_of="2026-07-24",
        score_date="2026-07-24",
        days=90,
        price_history_loader=external_loader,
    )

    assert payload["stock"]["ticker"] == "DETAIL"
    assert payload["score"]["net"] == 53
    assert [row["date"] for row in payload["price_history"]] == [
        "2026-07-23",
        "2026-07-24",
    ]
    assert payload["price_summary"]["change_pct"] == 25.0
    assert payload["price_source"]["provider"] == "Test Market API"
    assert loader_calls == [("DETAIL", "2026-07-24", 90)]
    volume = next(
        item for item in payload["evaluation_items"] if item["key"] == "volume_score"
    )
    assert volume["contribution"] == 16
    assert volume["reason"] == "Volume expanded versus the baseline."
    assert payload["evaluation_items"][-1]["key"] == "risk_score"


def test_stock_detail_payload_rejects_unknown_stock_and_invalid_days():
    conn = connection()
    with pytest.raises(ValueError, match="stock"):
        stock_detail_payload(conn, 999)
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker) VALUES('DAYS')"
    ).lastrowid
    with pytest.raises(ValueError, match="days"):
        stock_detail_payload(conn, stock_id, days=4)


def test_external_price_history_uses_provider_and_applies_as_of(monkeypatch):
    class FakeMoomooProvider:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def history(self, ticker, period):
            assert ticker == "EXTAPI"
            assert period in {"3mo", "6mo", "1y", "2y", "max"}
            return pd.DataFrame([
                {"date": "2026-07-23", "open": 7, "high": 9, "low": 6, "close": 8, "volume": 1000},
                {"date": "2026-07-24", "open": 9, "high": 11, "low": 8, "close": 10, "volume": 1200},
                {"date": "2026-07-25", "open": 11, "high": 13, "low": 10, "close": 12, "volume": 1400},
            ])

    monkeypatch.setattr("app.web_dashboard.MoomooOpenDProvider", FakeMoomooProvider)

    rows, source = external_price_history("EXTAPI", "2026-07-24", 90)

    assert [row["date"] for row in rows] == ["2026-07-23", "2026-07-24"]
    assert source["provider"] == "moomoo OpenD"
    assert source["status"] == "LIVE"
