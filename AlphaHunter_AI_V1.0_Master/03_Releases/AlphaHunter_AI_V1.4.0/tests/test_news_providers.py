import pandas as pd

from app.news_providers import AlpacaNewsProvider, FmpInformationProvider


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append({
            "url": url,
            "headers": headers,
            "params": dict(params or {}),
            "timeout": timeout,
        })
        return self.responses.pop(0)


def test_alpaca_fetches_top_candidates_in_one_paginated_symbol_query():
    session = FakeSession([
        FakeResponse({
            "news": [{
                "headline": "AAA awarded a contract",
                "summary": "Material multi-year agreement.",
                "content": "Full content",
                "source": "Benzinga",
                "created_at": "2026-07-29T10:00:00Z",
                "symbols": ["AAA"],
                "url": "https://example.test/aaa",
            }],
            "next_page_token": "next-token",
        }),
        FakeResponse({
            "news": [{
                "headline": "BBB launches new product",
                "created_at": "2026-07-29T09:00:00Z",
                "symbols": ["BBB"],
                "url": "https://example.test/bbb",
            }],
        }),
    ])
    provider = AlpacaNewsProvider("key", "secret", session=session)

    frame = provider.fetch_news(["BBB", "AAA"], "2026-07-29")

    assert frame["title"].tolist() == [
        "AAA awarded a contract",
        "BBB launches new product",
    ]
    assert frame["provider"].tolist() == ["ALPACA", "ALPACA"]
    assert session.calls[0]["params"]["symbols"] == "AAA,BBB"
    assert session.calls[0]["headers"]["APCA-API-KEY-ID"] == "key"
    assert session.calls[1]["params"]["page_token"] == "next-token"


def test_fmp_normalizes_press_releases_and_filters_earnings_calendar():
    session = FakeSession([
        FakeResponse([{
            "symbol": "AAA",
            "publishedDate": "2026-07-29 08:00:00",
            "title": "AAA strategic partnership",
            "text": "Company announcement",
            "site": "Company IR",
            "url": "https://example.test/aaa-release",
        }]),
        FakeResponse([
            {"symbol": "AAA", "date": "2026-08-10", "epsEstimated": 1.2},
            {"symbol": "OTHER", "date": "2026-08-11", "epsEstimated": 2.0},
        ]),
    ])
    provider = FmpInformationProvider("fmp-key", session=session)

    news = provider.fetch_press_releases(["AAA", "BBB"], "2026-07-29")
    events = provider.fetch_earnings_calendar(["AAA", "BBB"], "2026-07-29")

    assert news.iloc[0]["provider"] == "FMP"
    assert news.iloc[0]["related_securities"] == ["AAA"]
    assert events == [{"symbol": "AAA", "date": "2026-08-10", "epsEstimated": 1.2}]
    assert session.calls[0]["params"]["symbols"] == "AAA,BBB"
    assert session.calls[0]["params"]["apikey"] == "fmp-key"
    assert session.calls[1]["params"]["from"] == "2026-07-29"
    assert session.calls[1]["params"]["to"] == "2026-09-12"
