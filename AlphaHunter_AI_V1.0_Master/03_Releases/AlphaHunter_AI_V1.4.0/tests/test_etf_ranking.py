from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd
import pytest

import app.etf_ranking as etf_module
from app.etf_ranking import (
    ETF_UNIVERSE,
    EtfDataError,
    calculate_etf_metrics,
    etf_rankings_payload,
    leverage_fields,
    refresh_etf_rankings,
)


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema = (etf_module.__file__.replace("etf_ranking.py", "schema.sql"))
    with open(schema, encoding="utf-8") as handle:
        conn.executescript(handle.read())
    return conn


def history(days: int = 260, start: float = 100.0) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-02", periods=days)
    close = start * np.cumprod(np.full(days, 1.00045))
    return pd.DataFrame(
        {
            "date": dates.strftime("%Y-%m-%d"),
            "open": close * 0.999,
            "high": close * 1.003,
            "low": close * 0.997,
            "close": close,
            "adjusted_close": close,
            "volume": np.full(days, 1_000_000),
        }
    )


def test_calculate_etf_metrics_produces_bounded_score_and_risk():
    metrics = calculate_etf_metrics(
        history(),
        {"ETF_Data": {"Expense_Ratio": "0.03%"}},
        "米国株式・全市場",
    )

    assert metrics.price > 100
    assert metrics.annual_return > 0
    assert 0 <= metrics.risk_score <= 100
    assert metrics.risk_label in {"低", "中", "高"}
    assert 0 <= metrics.recommendation_score <= 100
    assert "経費率0.03%" in metrics.reason


@pytest.mark.parametrize(
    ("name", "expected_type", "expected_multiplier"),
    [
        ("Vanguard Total Market ETF", "STANDARD", 1.0),
        ("Direxion Daily Technology Bull 3X Shares", "LEVERAGED", 3.0),
        ("ProShares UltraShort S&P500 -2X", "INVERSE", -2.0),
        ("日経平均インバース・インデックス連動型上場投信", "INVERSE", -1.0),
    ],
)
def test_leverage_fields_detects_standard_leveraged_and_inverse(name, expected_type, expected_multiplier):
    result = leverage_fields({"General": {"Name": name}}, {"name": name, "category": "ETF"})

    assert result["leverage_type"] == expected_type
    assert result["leverage_multiplier"] == expected_multiplier


def test_leverage_fields_prefers_explicit_eodhd_ratio():
    result = leverage_fields(
        {"ETF_Data": {"Leverage_Ratio": "2x", "Is_Leveraged": True}},
        {"name": "Sample ETF", "category": "ETF"},
    )

    assert result == {"leverage_multiplier": 2.0, "leverage_type": "LEVERAGED"}


def test_rankings_payload_seeds_both_markets_in_recommendation_order():
    conn = connection()
    payload = etf_rankings_payload(conn)

    assert len(payload["rows"]) == len(ETF_UNIVERSE)
    us = [row for row in payload["rows"] if row["market"] == "US"]
    jp = [row for row in payload["rows"] if row["market"] == "JP"]
    assert len(us) == len(jp) == 8
    assert [row["recommendation_score"] for row in us] == sorted(
        [row["recommendation_score"] for row in us], reverse=True
    )
    assert payload["sources"]["US_PRICE_HISTORY"] == "MOOMOO_OPEND"
    assert payload["sources"]["JP_PRICE_HISTORY"] == "EODHD"
    assert all(row["leverage_type"] == "STANDARD" for row in payload["rows"])
    assert all(row["leverage_multiplier"] == 1 for row in payload["rows"])


def test_refresh_requires_eodhd_token_before_starting_opend():
    conn = connection()

    class MissingTokenClient:
        token = ""

    with pytest.raises(EtfDataError, match="EODHD_API_TOKEN"):
        refresh_etf_rankings(conn, eodhd_client=MissingTokenClient())


def test_refresh_uses_moomoo_for_us_and_eodhd_for_japan(monkeypatch):
    conn = connection()
    calls = {"moomoo": [], "profiles": [], "eod_history": []}

    monkeypatch.setattr(etf_module, "ensure_opend_running", lambda *args: False)

    class FakeMoomooProvider:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def history(self, ticker, period):
            calls["moomoo"].append((ticker, period))
            return history(start=100 + len(calls["moomoo"]))

    class FakeEodhdClient:
        token = "test-token"

        def profile(self, symbol):
            calls["profiles"].append(symbol)
            return {
                "General": {"Name": f"{symbol} ETF", "Category": "テスト分類"},
                "ETF_Data": {"Expense_Ratio": "0.10%", "Net_Assets": 1_000_000},
            }

        def history(self, symbol, period):
            calls["eod_history"].append((symbol, period))
            return history(start=200 + len(calls["eod_history"]))

    progress = []
    result = refresh_etf_rankings(
        conn,
        progress=lambda stage, status, message=None: progress.append((stage, status)),
        moomoo_provider_factory=FakeMoomooProvider,
        eodhd_client=FakeEodhdClient(),
    )

    assert result["updated"] == 16
    assert len(calls["moomoo"]) == 8
    assert len(calls["profiles"]) == 16
    assert len(calls["eod_history"]) == 8
    assert all(not ticker.endswith(".TSE") for ticker, _ in calls["moomoo"])
    assert all(symbol.endswith(".TSE") for symbol, _ in calls["eod_history"])
    assert conn.execute("SELECT COUNT(*) FROM etf_price_history").fetchone()[0] > 0
    sources = {
        (row["market"], row["price_source"], row["metadata_source"])
        for row in conn.execute("SELECT market,price_source,metadata_source FROM etf_instrument")
    }
    assert ("US", "MOOMOO_OPEND", "EODHD") in sources
    assert ("JP", "EODHD", "EODHD") in sources
    assert ("RANKING_SAVE", "COMPLETED") in progress
