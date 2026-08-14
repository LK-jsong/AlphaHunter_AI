from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pandas as pd

from app.news_intelligence import NEWS_MODEL_VERSION, sync_candidate_news


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def add_candidate(conn: sqlite3.Connection, ticker: str, net: float) -> int:
    stock_id = conn.execute(
        "INSERT INTO stock_master(ticker, company_name) VALUES(?, ?)",
        (ticker, f"{ticker} Corporation"),
    ).lastrowid
    conn.execute(
        """
        INSERT INTO scan_target(
            stock_id, added_date, last_qualified_date,
            reference_trade_date, reference_price
        ) VALUES(?, '2026-07-25', '2026-07-25', '2026-07-25', 5)
        """,
        (stock_id,),
    )
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, news_score, event_continuity_score,
            volume_score, float_score, insider_score, technical_score,
            fundamental_score, social_score, option_score,
            alpha_score, risk_score, net_score, rating, model_version
        ) VALUES(
            ?, '2026-07-25', 50, 50, 60, 55, 45, 65, 55, 45, 40,
            55, 20, ?, 'WATCH', 'moomoo-universe-v1'
        )
        """,
        (stock_id, net),
    )
    return stock_id


class FakeNewsProvider:
    def __init__(self):
        self.calls: list[str] = []

    def search_news(self, ticker: str, max_count: int = 100) -> pd.DataFrame:
        assert max_count == 100
        self.calls.append(ticker)
        return pd.DataFrame([
            {
                "title": f"{ticker} awarded a contract",
                "news_sub_type": "NEWS",
                "source": "Reuters",
                "publish_time": "2026-07-25T12:00:00+00:00",
                "related_securities": [f"US.{ticker}"],
                "url": f"https://example.test/{ticker}/contract",
            },
            {
                "title": "Unrelated market story",
                "news_sub_type": "NEWS",
                "source": "Other",
                "publish_time": "2026-07-25T11:00:00+00:00",
                "related_securities": ["US.OTHER"],
                "url": f"https://example.test/{ticker}/unrelated",
            },
        ])


def test_news_sync_fetches_only_pre_news_top_50_candidates():
    conn = connection()
    stock_ids = {}
    for index in range(55):
        ticker = f"T{index:02d}"
        stock_ids[ticker] = add_candidate(conn, ticker, 100 - index)
    provider = FakeNewsProvider()

    result = sync_candidate_news(
        conn,
        "2026-07-25",
        limit=50,
        max_items=100,
        provider=provider,
    )

    assert result.requested == 50
    assert result.completed == 50
    assert result.failed == 0
    assert result.saved == 50
    assert provider.calls == [f"T{index:02d}" for index in range(50)]
    assert conn.execute("SELECT COUNT(*) FROM news_item").fetchone()[0] == 50
    assert conn.execute("SELECT COUNT(*) FROM event_intelligence").fetchone()[0] == 50

    scored = conn.execute(
        "SELECT * FROM score_daily WHERE stock_id=? AND score_date='2026-07-25'",
        (stock_ids["T00"],),
    ).fetchone()
    assert scored["news_score"] > 50
    assert scored["event_continuity_score"] > 50
    assert scored["model_version"] == NEWS_MODEL_VERSION
    assert conn.execute(
        """
        SELECT COUNT(*) FROM score_component
        WHERE stock_id=? AND model_version=?
          AND component_name IN ('NEWS', 'EVENT_CONTINUITY')
        """,
        (stock_ids["T00"], NEWS_MODEL_VERSION),
    ).fetchone()[0] == 2

    not_fetched = conn.execute(
        "SELECT * FROM score_daily WHERE stock_id=? AND score_date='2026-07-25'",
        (stock_ids["T50"],),
    ).fetchone()
    assert not_fetched["news_score"] == 50
    assert not_fetched["model_version"] == "moomoo-universe-v1"


def test_news_sync_deduplicates_repeat_runs():
    conn = connection()
    stock_id = add_candidate(conn, "DUP", 90)
    provider = FakeNewsProvider()

    first = sync_candidate_news(conn, "2026-07-25", limit=1, provider=provider)
    second = sync_candidate_news(conn, "2026-07-25", limit=1, provider=provider)

    assert first.saved == 1
    assert second.saved == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM news_item WHERE stock_id=?", (stock_id,)
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM event_intelligence WHERE stock_id=?", (stock_id,)
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT repeat_count_30d FROM event_intelligence WHERE stock_id=?",
        (stock_id,),
    ).fetchone()[0] == 0


def test_default_pipeline_uses_alpaca_and_fmp_without_opend_fallback(monkeypatch):
    conn = connection()
    add_candidate(conn, "AAA", 90)
    add_candidate(conn, "BBB", 80)

    class FakeAlpaca:
        def __init__(self, key, secret):
            assert (key, secret) == ("alpaca-key", "alpaca-secret")
            self.enabled = True

        def fetch_news(self, tickers, as_of):
            assert tickers == ["AAA", "BBB"]
            assert as_of == "2026-07-25"
            return pd.DataFrame([{
                "title": "AAA awarded a contract",
                "summary": "Material agreement",
                "content": "",
                "news_sub_type": "NEWS",
                "source": "Benzinga",
                "publish_time": "2026-07-25T10:00:00Z",
                "related_securities": ["AAA"],
                "url": "https://example.test/alpaca-aaa",
                "provider": "ALPACA",
            }])

    class FakeFmp:
        def __init__(self, key):
            assert key == "fmp-key"
            self.enabled = True

        def fetch_press_releases(self, tickers, as_of):
            return pd.DataFrame([{
                "title": "AAA strategic partnership",
                "summary": "Company IR release",
                "content": "",
                "news_sub_type": "PRESS_RELEASE",
                "source": "Company IR",
                "publish_time": "2026-07-25T09:00:00Z",
                "related_securities": ["AAA"],
                "url": "https://example.test/fmp-aaa",
                "provider": "FMP",
            }])

        def fetch_earnings_calendar(self, tickers, as_of, future_days):
            assert future_days == 45
            return [{
                "symbol": "AAA",
                "date": "2026-08-10",
                "epsEstimated": 1.2,
            }]

    class ForbiddenOpenD:
        def __init__(self, **kwargs):
            raise AssertionError("OpenD news fallback should not be constructed")

    fake_settings = SimpleNamespace(
        moomoo_news_candidate_limit=50,
        moomoo_news_max_items=100,
        news_provider_order=("alpaca", "fmp", "opend"),
        alpaca_api_key="alpaca-key",
        alpaca_api_secret="alpaca-secret",
        fmp_api_key="fmp-key",
        fmp_earnings_future_days=45,
    )
    monkeypatch.setattr("app.news_intelligence.settings", fake_settings)
    monkeypatch.setattr("app.news_intelligence.AlpacaNewsProvider", FakeAlpaca)
    monkeypatch.setattr("app.news_intelligence.FmpInformationProvider", FakeFmp)
    monkeypatch.setattr("app.news_intelligence.MoomooOpenDProvider", ForbiddenOpenD)

    result = sync_candidate_news(conn, "2026-07-25")

    assert result.completed == 2
    assert result.saved == 2
    assert [source["status"] for source in result.sources] == [
        "SUCCESS",
        "SUCCESS",
        "FALLBACK_NOT_NEEDED",
    ]
    assert conn.execute("SELECT COUNT(*) FROM news_item").fetchone()[0] == 2
    event = conn.execute(
        "SELECT event_type, event_time FROM corporate_event"
    ).fetchone()
    assert event["event_type"] == "EARNINGS_SCHEDULED"
    assert event["event_time"] == "2026-08-10T00:00:00+00:00"
