from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from app.market_data import (
    MarketDataError,
    MoomooOpenDProvider,
    YahooFinanceProvider,
    period_date_range,
)


def test_period_date_range_supports_importer_syntax():
    today = date(2026, 7, 25)
    assert period_date_range("6mo", today) == ("2026-01-25", "2026-07-25")
    assert period_date_range("1y", today) == ("2025-07-25", "2026-07-25")
    assert period_date_range("ytd", today) == ("2026-01-01", "2026-07-25")
    with pytest.raises(MarketDataError):
        period_date_range("weekly", today)


def test_yahoo_provider_translates_us_share_class_separator(monkeypatch):
    calls = []

    def download(ticker, **kwargs):
        calls.append((ticker, kwargs))
        return pd.DataFrame([
            {
                "Date": "2026-07-30", "Open": 10, "High": 11,
                "Low": 9, "Close": 10.5, "Volume": 1000,
            }
        ])

    monkeypatch.setitem(
        __import__("sys").modules,
        "yfinance",
        SimpleNamespace(download=download),
    )

    result = YahooFinanceProvider().history("PBR.A", "6mo")

    assert calls[0][0] == "PBR-A"
    assert result.iloc[0]["close"] == 10.5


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
    monkeypatch.setattr(MoomooOpenDProvider, "_ensure_available", lambda self: None)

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
    monkeypatch.setattr(MoomooOpenDProvider, "_ensure_available", lambda self: None)

    with pytest.raises(MarketDataError, match="no quote permission"):
        MoomooOpenDProvider().history("US.AAPL", "1mo")


def test_moomoo_screener_excludes_restricted_and_otc_stocks(monkeypatch):
    class Filter:
        pass

    class Record:
        def __init__(self, code):
            self.stock_code = code
            self.stock_name = code
            self.cur_price = 5
            self.market_val = 1_000_000
            self.volume_ratio = 1
            self.change_rate_begin_year = 0
            self.cur_price_to_highest52_weeks_ratio = 0
            self.cur_price_to_lowest52_weeks_ratio = 0
            self.pe_ttm = 10
            self.__dict__[("turnover", 1)] = 100_000

    class FakeQuoteContext:
        def __init__(self, host, port):
            self.closed = False

        def get_stock_filter(self, market, filter_list, begin, num):
            return 0, (
                True,
                4,
                [
                    Record("US.GOOD"),
                    Record("US.HALTED"),
                    Record("US.OTC"),
                    Record("US.DELISTED"),
                ],
            )

        def get_stock_basicinfo(self, market, security_type):
            return 0, pd.DataFrame([
                {"code": "US.GOOD", "exchange_type": "US_NASDAQ", "delisting": False},
                {"code": "US.HALTED", "exchange_type": "US_NYSE", "delisting": False},
                {"code": "US.OTC", "exchange_type": "US_PINK", "delisting": False},
                {"code": "US.DELISTED", "exchange_type": "US_AMEX", "delisting": True},
            ])

        def get_market_snapshot(self, codes):
            assert codes == ["US.GOOD", "US.HALTED"]
            return 0, pd.DataFrame([
                {"code": "US.GOOD", "sec_status": "NORMAL", "suspension": False},
                {"code": "US.HALTED", "sec_status": "SUSPENDED", "suspension": True},
            ])

        def close(self):
            self.closed = True

    fields = SimpleNamespace(
        CUR_PRICE="CUR_PRICE",
        MARKET_VAL="MARKET_VAL",
        VOLUME_RATIO="VOLUME_RATIO",
        PE_TTM="PE_TTM",
        CHANGE_RATE_BEGIN_YEAR="CHANGE_RATE_BEGIN_YEAR",
        CUR_PRICE_TO_HIGHEST52_WEEKS_RATIO="HIGH_RATIO",
        CUR_PRICE_TO_LOWEST52_WEEKS_RATIO="LOW_RATIO",
        TURNOVER="TURNOVER",
    )
    fake_sdk = SimpleNamespace(
        AccumulateFilter=Filter,
        Market=SimpleNamespace(US="US"),
        OpenQuoteContext=FakeQuoteContext,
        RET_OK=0,
        SecurityType=SimpleNamespace(STOCK="STOCK"),
        SimpleFilter=Filter,
        StockField=fields,
    )
    monkeypatch.setitem(__import__("sys").modules, "moomoo", fake_sdk)
    monkeypatch.setattr(MoomooOpenDProvider, "_ensure_available", lambda self: None)

    result = MoomooOpenDProvider(request_interval_seconds=0).screen_stocks(10)

    assert result["stock_code"].tolist() == ["US.GOOD"]
    assert result["exchange_type"].tolist() == ["US_NASDAQ"]
    assert result["sec_status"].tolist() == ["NORMAL"]


def test_moomoo_fetch_industries_uses_only_industry_plates(monkeypatch):
    class FakeQuoteContext:
        def __init__(self, host, port):
            pass

        def get_owner_plate(self, codes):
            assert codes == ["US.JPM", "US.AAPL"]
            return 0, pd.DataFrame([
                {
                    "code": "US.JPM", "plate_name": "Banks",
                    "plate_type": "INDUSTRY",
                },
                {
                    "code": "US.JPM", "plate_name": "High Dividend",
                    "plate_type": "CONCEPT",
                },
                {
                    "code": "US.AAPL", "plate_name": "Consumer Electronics",
                    "plate_type": "Plate.INDUSTRY",
                },
            ])

        def close(self):
            pass

    fake_sdk = SimpleNamespace(OpenQuoteContext=FakeQuoteContext, RET_OK=0)
    monkeypatch.setitem(__import__("sys").modules, "moomoo", fake_sdk)
    monkeypatch.setattr(MoomooOpenDProvider, "_ensure_available", lambda self: None)

    industries = MoomooOpenDProvider().fetch_industries(["JPM", "US.AAPL"])

    assert industries == {
        "US.JPM": "Banks",
        "US.AAPL": "Consumer Electronics",
    }
