from datetime import datetime, timezone
from pathlib import Path
import sqlite3

import pandas as pd
import pytest

from app.market_data import MarketDataError
from app.news_intelligence import NewsSyncResult
from app.scan_targets import ScanThresholds
from app.schema_migrations import apply_schema_migrations
from app.web_dashboard import (
    dashboard_payload,
    external_price_history,
    market_news_payload,
    run_scan,
    scan_targets_payload,
    signals_payload,
    stock_detail_payload,
    validate_thresholds,
)


ROOT = Path(__file__).resolve().parents[1]


def test_top20_markup_supports_split_change_and_extreme_move_sorting():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert 'data-result-sort="price_change"' in html
    assert 'data-result-sort="price_change_pct"' in html
    assert 'data-result-sort="extreme_move_risk_score"' in html
    assert 'key !== "net"' in script
    assert 'Number(b.net ?? -1) - Number(a.net ?? -1)' in script


def test_top20_and_scan_targets_render_moomoo_ticker_links():
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert "function moomooTickerLink" in script
    link_call = "moomooTickerLink(row.ticker, { exchange: row.exchange })"
    assert script.count(link_call) >= 2


def test_market_failure_action_controls_are_rendered():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    for action in ("retry", "stored", "news_only", "cancel"):
        assert f'data-refresh-action="{action}"' in html
    assert "/api/scan-targets/refresh-action" in script
    assert "AWAITING_ACTION" in script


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
        """
        INSERT INTO stock_master(ticker, company_name, exchange, industry)
        VALUES('HIST','History Inc','NASDAQ','Software')
        """
    ).lastrowid
    conn.execute(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, '2026-07-23', 4, 700000)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, '2026-07-24', 5, 750000)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, alpha_score, risk_score, net_score, rating
        ) VALUES(?, '2026-07-24', 80, 20, 71, 'FOCUS')
        """,
        (stock_id,),
    )
    first_thresholds = ScanThresholds(10)
    first = run_scan(conn, first_thresholds, "2026-07-24")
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
    assert historical["results"][0]["industry"] == "Software"
    assert historical["results"][0]["previous_close"] == 4
    assert historical["results"][0]["price_change"] == 1
    assert historical["results"][0]["price_change_pct"] == 25
    assert historical["results"][0]["extreme_move_risk_score"] == 31.25
    assert historical["results"][0]["extreme_move_risk_level"] == "NORMAL"
    assert historical["results"][0]["upside_score"] == 80
    assert historical["results"][0]["direction_label"] == "BULLISH"
    assert historical["results"][0]["predicted_for_date"] == "2026-07-27"
    assert historical["scan_datetime"] == first_scan_datetime
    assert historical["results"][0]["scan_datetime"] == first_scan_datetime
    assert historical["is_historical"] is True
    assert [item["run_id"] for item in historical["history"]] == [
        second["run_id"],
        first["run_id"],
    ]


def test_same_day_rescan_replaces_previous_snapshot():
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name) VALUES('DAILY','Daily Inc')"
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

    first = run_scan(conn, ScanThresholds(10), "2026-07-25")
    conn.execute(
        "UPDATE score_daily SET net_score=33 WHERE stock_id=?",
        (stock_id,),
    )
    second = run_scan(conn, ScanThresholds(20), "2026-07-25")

    assert second["run_id"] != first["run_id"]
    assert conn.execute(
        "SELECT COUNT(*) FROM scan_run WHERE scan_date='2026-07-25'"
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM scan_run_result"
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT 1 FROM scan_run WHERE run_id=?", (first["run_id"],)
    ).fetchone() is None

    latest = dashboard_payload(conn, "2026-07-25")
    assert latest["run_id"] == second["run_id"]
    assert latest["thresholds"] == {"max_price": 20.0}
    assert latest["results"][0]["net"] == 33
    assert [item["run_id"] for item in latest["history"]] == [second["run_id"]]


def test_schema_migration_keeps_latest_existing_run_per_day():
    conn = connection()
    conn.execute("DROP INDEX idx_scan_run_date_unique")
    values = (
        "2026-07-25", "2026-07-25T08:00:00+00:00",
        "2026-07-25T08:00:00+00:00", "2026-07-25T08:01:00+00:00",
        0, 10, 0, 0, 0, 0, 0, 0, 0,
    )
    first_id = conn.execute(
        """
        INSERT INTO scan_run(
            scan_date, scan_datetime, started_at, completed_at,
            min_price, max_price, min_dollar_volume, min_market_cap,
            max_market_age_days, target_count, added_count, removed_count,
            evaluated_count
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        values,
    ).lastrowid
    second_values = list(values)
    second_values[1] = "2026-07-25T09:00:00+00:00"
    second_values[2] = "2026-07-25T09:00:00+00:00"
    second_values[3] = "2026-07-25T09:01:00+00:00"
    second_id = conn.execute(
        """
        INSERT INTO scan_run(
            scan_date, scan_datetime, started_at, completed_at,
            min_price, max_price, min_dollar_volume, min_market_cap,
            max_market_age_days, target_count, added_count, removed_count,
            evaluated_count
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        second_values,
    ).lastrowid

    apply_schema_migrations(conn)

    assert conn.execute(
        "SELECT run_id FROM scan_run WHERE scan_date='2026-07-25'"
    ).fetchone()[0] == second_id
    assert conn.execute(
        "SELECT 1 FROM scan_run WHERE run_id=?", (first_id,)
    ).fetchone() is None
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO scan_run(
                scan_date, scan_datetime, started_at, completed_at,
                min_price, max_price, min_dollar_volume, min_market_cap,
                max_market_age_days, target_count, added_count, removed_count,
                evaluated_count
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            values,
        )


def test_threshold_validation_rejects_negative_max_price():
    with pytest.raises(ValueError, match="max_price"):
        validate_thresholds({"max_price": -1})

    validated = validate_thresholds({"max_price": ""})
    assert validated.max_price == 100


def test_refresh_starts_opend_before_syncing_market_data(monkeypatch):
    conn = connection()
    calls = []
    progress = []

    def ensure(host, port, executable, timeout):
        calls.append(("ensure", host, port, executable, timeout))

    def sync(db, max_price, as_of, snapshot_time=None):
        assert db is conn
        calls.append(("sync", max_price, as_of))

    class NewsResult:
        def to_dict(self):
            return {"requested": 0, "completed": 0, "saved": 0, "failed": 0, "errors": ()}

    def sync_news(db, as_of):
        assert db is conn
        calls.append(("news", as_of))
        return NewsResult()

    monkeypatch.setattr("app.web_dashboard.ensure_opend_running", ensure)
    monkeypatch.setattr("app.web_dashboard.sync_us_universe", sync)
    monkeypatch.setattr("app.web_dashboard.sync_candidate_news", sync_news)

    run_scan(
        conn,
        ScanThresholds(max_price=100),
        "2026-07-25",
        refresh_market=True,
        progress=lambda stage, status, message=None: progress.append((stage, status)),
    )

    assert calls[0][0] == "ensure"
    assert calls[1] == ("sync", 100, "2026-07-25")
    assert calls[2] == ("news", "2026-07-25")
    assert progress == [
        ("OPEND_CONNECTION", "RUNNING"),
        ("OPEND_CONNECTION", "COMPLETED"),
        ("MARKET_UNIVERSE", "RUNNING"),
        ("MARKET_UNIVERSE", "COMPLETED"),
        ("TARGET_SELECTION", "RUNNING"),
        ("TARGET_SELECTION", "COMPLETED"),
        ("PRELIMINARY_ALERTS", "RUNNING"),
        ("PRELIMINARY_ALERTS", "COMPLETED"),
        ("NEWS_SYNC", "RUNNING"),
        ("NEWS_SYNC", "COMPLETED"),
        ("FINAL_ALERTS", "RUNNING"),
        ("FINAL_ALERTS", "COMPLETED"),
        ("TOP20_SAVE", "RUNNING"),
        ("TOP20_SAVE", "COMPLETED"),
    ]


def test_stored_market_mode_freezes_targets_and_saves_partial(monkeypatch):
    conn = connection()
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker,company_name,exchange) VALUES('SAFE','Safe Inc','NASDAQ')"
    ).lastrowid
    conn.execute(
        "INSERT INTO stock_daily(stock_id,trade_date,close,dollar_volume) VALUES(?,'2026-07-25',10,1000000)",
        (stock_id,),
    )
    conn.execute(
        "INSERT INTO score_daily(stock_id,score_date,alpha_score,risk_score,net_score,rating) VALUES(?,'2026-07-25',70,20,50,'WATCH')",
        (stock_id,),
    )
    conn.execute(
        """INSERT INTO scan_target(
            stock_id,added_date,last_qualified_date,reference_trade_date,
            reference_price,reference_dollar_volume
        ) VALUES(?,'2026-07-25','2026-07-25','2026-07-25',10,1000000)""",
        (stock_id,),
    )

    class NewsResult:
        def to_dict(self):
            return {"requested": 0, "completed": 0, "saved": 0, "failed": 0, "errors": ()}

    monkeypatch.setattr("app.web_dashboard.sync_candidate_news", lambda db, as_of: NewsResult())
    monkeypatch.setattr("app.web_dashboard.generate_extreme_move_alerts", lambda *args, **kwargs: None)
    progress = []
    result = run_scan(
        conn, ScanThresholds(100), "2026-07-25", refresh_market=True,
        market_mode="stored", prior_market_error="OpenD failed",
        progress=lambda stage, status, message=None: progress.append((stage, status)),
    )

    assert result["status"] == "PARTIAL"
    assert result["market_source"] == "stored"
    assert result["added"] == [] and result["removed"] == []
    assert conn.execute("SELECT status FROM scan_run WHERE run_id=?", (result["run_id"],)).fetchone()[0] == "PARTIAL"
    assert ("MARKET_UNIVERSE", "PARTIAL") in progress
    assert ("TARGET_SELECTION", "PARTIAL") in progress


def test_market_failure_uses_yahoo_fallback_and_marks_partial(monkeypatch):
    conn = connection()
    monkeypatch.setattr("app.web_dashboard.ensure_opend_running", lambda *args: None)
    monkeypatch.setattr(
        "app.web_dashboard.sync_us_universe",
        lambda *args, **kwargs: (_ for _ in ()).throw(MarketDataError("OpenD failed")),
    )
    monkeypatch.setattr(
        "app.web_dashboard.refresh_scan_targets_from_yahoo",
        lambda *args, **kwargs: {"requested": 1, "updated": 1, "failed": 0, "errors": []},
    )
    monkeypatch.setattr("app.web_dashboard.sync_candidate_news", lambda *args: NewsSyncResult(0, 0, 0, 0))
    monkeypatch.setattr("app.web_dashboard.generate_extreme_move_alerts", lambda *args, **kwargs: None)

    result = run_scan(
        conn, ScanThresholds(100), "2026-07-25", refresh_market=True,
    )

    assert result["status"] == "PARTIAL"
    assert result["market_source"] == "yahoo"
    assert result["yahoo_fallback"]["updated"] == 1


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


def test_scan_targets_payload_returns_industry_and_latest_price_change():
    conn = connection()
    stock_id = conn.execute(
        """
        INSERT INTO stock_master(ticker, company_name, exchange, sector, industry)
        VALUES('BANK', 'Bank Corp', 'NYSE', 'Financials', 'Banks')
        """
    ).lastrowid
    conn.executemany(
        """
        INSERT INTO stock_daily(stock_id, trade_date, close, dollar_volume)
        VALUES(?, ?, ?, 500000)
        """,
        [
            (stock_id, "2026-07-24", 8.0),
            (stock_id, "2026-07-25", 8.8),
        ],
    )
    conn.execute(
        """
        INSERT INTO scan_target(
            stock_id, added_date, last_qualified_date,
            reference_trade_date, reference_price
        ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', 8.8)
        """,
        (stock_id,),
    )

    target = scan_targets_payload(conn)["targets"][0]

    assert target["industry"] == "Banks"
    assert target["market_date"] == "2026-07-25"
    assert target["previous_close"] == 8.0
    assert target["price_change"] == pytest.approx(0.8)
    assert target["price_change_pct"] == pytest.approx(10.0)


def test_scan_targets_payload_sorts_price_change_amount_and_percent_independently():
    conn = connection()
    for ticker, previous_close, close in [
        ("AMOUNT", 100.0, 110.0),
        ("PERCENT", 1.0, 1.2),
    ]:
        stock_id = conn.execute(
            "INSERT INTO stock_master(ticker, company_name) VALUES(?, ?)",
            (ticker, ticker),
        ).lastrowid
        conn.executemany(
            """
            INSERT INTO stock_daily(stock_id, trade_date, close)
            VALUES(?, ?, ?)
            """,
            [
                (stock_id, "2026-07-24", previous_close),
                (stock_id, "2026-07-25", close),
            ],
        )
        conn.execute(
            """
            INSERT INTO scan_target(
                stock_id, added_date, last_qualified_date,
                reference_trade_date, reference_price
            ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', ?)
            """,
            (stock_id, close),
        )

    by_amount = scan_targets_payload(
        conn, sort="price_change", direction="desc"
    )
    by_percent = scan_targets_payload(
        conn, sort="price_change_pct", direction="desc"
    )

    assert [row["ticker"] for row in by_amount["targets"]] == [
        "AMOUNT",
        "PERCENT",
    ]
    assert [row["ticker"] for row in by_percent["targets"]] == [
        "PERCENT",
        "AMOUNT",
    ]
    assert by_percent["filters"]["sort"] == "price_change_pct"


def test_scan_targets_payload_uses_net_desc_as_secondary_sort():
    conn = connection()
    for ticker, price, net in [
        ("LOW", 4.0, 10.0),
        ("TIE_LOW_NET", 5.0, 20.0),
        ("TIE_HIGH_NET", 5.0, 80.0),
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

    ascending = scan_targets_payload(conn, sort="price", direction="asc")
    descending = scan_targets_payload(conn, sort="price", direction="desc")

    assert [row["ticker"] for row in ascending["targets"]] == [
        "LOW",
        "TIE_HIGH_NET",
        "TIE_LOW_NET",
    ]
    assert [row["ticker"] for row in descending["targets"]] == [
        "TIE_HIGH_NET",
        "TIE_LOW_NET",
        "LOW",
    ]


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


def test_market_news_payload_groups_articles_and_evaluates_last_24_hours():
    conn = connection()
    software = conn.execute(
        """
        INSERT INTO stock_master(ticker, company_name, industry)
        VALUES('SOFT', 'Software Corp', 'Software')
        """
    ).lastrowid
    bank = conn.execute(
        """
        INSERT INTO stock_master(ticker, company_name, industry)
        VALUES('BANK', 'Bank Corp', 'Banks')
        """
    ).lastrowid
    for stock_id, digest in ((software, "contract-soft"), (bank, "contract-bank")):
        conn.execute(
            """
            INSERT INTO news_item(
                stock_id, published_at, headline, summary, source_name,
                source_url, dedupe_hash, sentiment, relevance_score
            ) VALUES(
                ?, '2026-07-29T11:00:00+00:00',
                'Companies awarded a major contract', 'Multi-year agreement announced.',
                'Test News', 'https://example.com/contract', ?, 0.7, 0.8
            )
            """,
            (stock_id, digest),
        )
    conn.execute(
        """
        INSERT INTO news_item(
            stock_id, published_at, headline, source_name,
            source_url, dedupe_hash, sentiment, relevance_score
        ) VALUES(
            ?, '2026-07-29T10:00:00+00:00', 'Company announces public offering',
            'Test News', 'https://example.com/offering', 'offering', 0, 0.6
        )
        """,
        (software,),
    )
    conn.execute(
        """INSERT INTO event_intelligence(
            stock_id,event_code,category_code,polarity,signed_score,confidence,
            materiality_score,severity,event_time,available_time,title,
            evidence_json,model_version,classification_method,review_status
        ) VALUES(?,'PUBLIC_OFFERING','FINANCING',-1,-80,0.91,88,'CRITICAL',
                 '2026-07-29','2026-07-29T10:00:00+00:00',
                 'Company announces public offering',
                 '["public offering"]','openai:gpt-5.6-luna','AI','AUTO_ACCEPTED')""",
        (software,),
    )
    conn.execute(
        """
        INSERT INTO news_item(
            stock_id, published_at, headline, source_name,
            dedupe_hash, sentiment, relevance_score
        ) VALUES(
            ?, '2026-07-28T11:59:00+00:00', 'Old news',
            'Test News', 'old', 0, 0
        )
        """,
        (software,),
    )

    payload = market_news_payload(
        conn,
        now=datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc),
    )

    assert payload["summary"] == {
        "total": 2,
        "positive": 1,
        "negative": 1,
        "neutral": 0,
    }
    contract = next(item for item in payload["events"] if "contract" in item["headline"])
    assert contract["evaluation"] == "POSITIVE"
    assert contract["industries"] == ["Banks", "Software"]
    assert contract["tickers"] == ["BANK", "SOFT"]
    offering = next(item for item in payload["events"] if "offering" in item["headline"])
    assert offering["evaluation_label"] == "悪材料"
    assert offering["classification_method"] == "AI"
    assert offering["confidence"] == 0.91
    assert offering["evidence_quotes"] == ["public offering"]


def test_market_news_payload_rejects_invalid_window():
    with pytest.raises(ValueError, match="hours"):
        market_news_payload(connection(), hours=0)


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
