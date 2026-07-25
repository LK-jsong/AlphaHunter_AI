from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from app.market_data import MarketDataError, MoomooOpenDProvider, period_date_range


def test_period_date_range_supports_importer_syntax():
    today = date(2026, 7, 25)
    assert period_date_range("6mo", today) == ("2026-01-25", "2026-07-25")
    assert period_date_range("1y", today) == ("2025-07-25", "2026-07-25")
    assert period_date_range("ytd", today) == ("2026-01-01", "2026-07-25")
    with pytest.raises(MarketDataError):
        period_date_range("weekly", today)


def test_moomoo_provider_pages_and_normalizes(monkeypatch):
    calls = []

    class FakeQuoteContext:
        def __init__(self, host, port):
            assert host == "127.0.0.1"
            assert port == 11111
            self.closed = False

        def request_history_kline(self, code, **kwargs):
            calls.append((code, kwargs))
            if kwargs["page_req_key"] is None:
                return 0, pd.DataFrame(
                    [{
                        "time_key": "2026-07-23 00:00:00",
                        "open": 10,
                        "high": 12,
                        "low": 9,
                        "close": 11,
                        "volume": 100,
                    }]
                ), b"next"
            return 0, pd.DataFrame(
                [{
                    "time_key": "2026-07-24 00:00:00",
                    "open": 11,
                    "high": 13,
                    "low": 10,
                    "close": 12,
                    "volume": 200,
                }]
            ), None

        def close(self):
            self.closed = True

    fake_sdk = SimpleNamespace(
        AuType=SimpleNamespace(QFQ="qfq", HFQ="hfq", NONE="none"),
        KLType=SimpleNamespace(K_DAY="day"),
        OpenQuoteContext=FakeQuoteContext,
        RET_OK=0,
    )
    monkeypatch.setitem(__import__("sys").modules, "moomoo", fake_sdk)

    result = MoomooOpenDProvider().history("aapl", "6mo")

    assert [call[0] for call in calls] == ["US.AAPL", "US.AAPL"]
    assert calls[1][1]["page_req_key"] == b"next"
    assert result["date"].tolist() == ["2026-07-23", "2026-07-24"]
    assert result["close"].tolist() == [11, 12]


def test_moomoo_provider_surfaces_opend_error(monkeypatch):
    class FailingQuoteContext:
        def __init__(self, host, port):
            pass

        def request_history_kline(self, code, **kwargs):
            return -1, "no quote permission", None

        def close(self):
            pass

    fake_sdk = SimpleNamespace(
        AuType=SimpleNamespace(QFQ="qfq", HFQ="hfq", NONE="none"),
        KLType=SimpleNamespace(K_DAY="day"),
        OpenQuoteContext=FailingQuoteContext,
        RET_OK=0,
    )
    monkeypatch.setitem(__import__("sys").modules, "moomoo", fake_sdk)

    with pytest.raises(MarketDataError, match="no quote permission"):
        MoomooOpenDProvider().history("US.AAPL", "1mo")
