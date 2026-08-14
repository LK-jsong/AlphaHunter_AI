from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
import time
from typing import Any

import pandas as pd
import requests


class NewsProviderError(RuntimeError):
    pass


def _request_json(
    session: requests.Session,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, object] | None = None,
    timeout_seconds: int = 30,
    max_retries: int = 3,
) -> Any:
    for attempt in range(max_retries):
        try:
            response = session.get(
                url,
                headers=headers,
                params=params,
                timeout=timeout_seconds,
            )
        except requests.RequestException as exc:
            if attempt == max_retries - 1:
                raise NewsProviderError(f"News request failed: {url}: {exc}") from exc
            time.sleep(2 ** attempt)
            continue
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError as exc:
                raise NewsProviderError(f"News provider returned invalid JSON: {url}") from exc
        if response.status_code in {429, 500, 502, 503, 504} and attempt < max_retries - 1:
            retry_after = response.headers.get("Retry-After")
            time.sleep(float(retry_after) if retry_after else 2 ** attempt)
            continue
        raise NewsProviderError(
            f"News provider returned HTTP {response.status_code}: {url}"
        )
    raise NewsProviderError(f"News request exhausted retries: {url}")


def _empty_news_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "title", "summary", "content", "news_sub_type", "source",
        "publish_time", "related_securities", "url", "provider",
    ])


@dataclass
class AlpacaNewsProvider:
    api_key: str
    api_secret: str
    base_url: str = "https://data.alpaca.markets/v1beta1/news"
    timeout_seconds: int = 30
    max_pages: int = 20
    session: requests.Session = field(default_factory=requests.Session)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key.strip() and self.api_secret.strip())

    def fetch_news(
        self,
        tickers: list[str],
        as_of: str,
        *,
        lookback_days: int = 30,
    ) -> pd.DataFrame:
        if not self.enabled:
            raise NewsProviderError("Alpaca API credentials are not configured.")
        symbols = sorted({ticker.strip().upper() for ticker in tickers if ticker.strip()})
        if not symbols:
            return _empty_news_frame()
        end = date.fromisoformat(as_of) + timedelta(days=1)
        start = end - timedelta(days=lookback_days)
        headers = {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.api_secret,
        }
        params: dict[str, object] = {
            "symbols": ",".join(symbols),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "sort": "desc",
            "limit": 50,
            "include_content": "true",
        }
        articles: list[dict] = []
        for _ in range(self.max_pages):
            payload = _request_json(
                self.session,
                self.base_url,
                headers=headers,
                params=params,
                timeout_seconds=self.timeout_seconds,
            )
            if not isinstance(payload, dict):
                raise NewsProviderError("Alpaca news response must be an object.")
            page = payload.get("news", [])
            if not isinstance(page, list):
                raise NewsProviderError("Alpaca news response omitted the news list.")
            articles.extend(item for item in page if isinstance(item, dict))
            token = payload.get("next_page_token")
            if not token:
                break
            params["page_token"] = token

        records = []
        for item in articles:
            records.append({
                "title": item.get("headline") or item.get("title") or "",
                "summary": item.get("summary") or "",
                "content": item.get("content") or "",
                "news_sub_type": "NEWS",
                "source": item.get("source") or "Benzinga via Alpaca",
                "publish_time": item.get("created_at") or item.get("updated_at") or "",
                "related_securities": item.get("symbols") or [],
                "url": item.get("url") or "",
                "provider": "ALPACA",
            })
        return pd.DataFrame.from_records(records) if records else _empty_news_frame()


@dataclass
class FmpInformationProvider:
    api_key: str
    base_url: str = "https://financialmodelingprep.com/stable"
    timeout_seconds: int = 30
    session: requests.Session = field(default_factory=requests.Session)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key.strip())

    def _get(self, path: str, params: dict[str, object]) -> Any:
        if not self.enabled:
            raise NewsProviderError("FMP API key is not configured.")
        return _request_json(
            self.session,
            f"{self.base_url.rstrip('/')}/{path.lstrip('/')}",
            params={**params, "apikey": self.api_key},
            timeout_seconds=self.timeout_seconds,
        )

    def fetch_press_releases(
        self,
        tickers: list[str],
        as_of: str,
        *,
        limit: int = 1000,
    ) -> pd.DataFrame:
        del as_of
        symbols = sorted({ticker.strip().upper() for ticker in tickers if ticker.strip()})
        if not symbols:
            return _empty_news_frame()
        payload = self._get(
            "news/press-releases",
            {"symbols": ",".join(symbols), "page": 0, "limit": limit},
        )
        if isinstance(payload, dict):
            payload = payload.get("data") or payload.get("results") or []
        if not isinstance(payload, list):
            raise NewsProviderError("FMP press-release response must be a list.")
        records = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            symbol = item.get("symbol") or item.get("ticker") or ""
            related = item.get("symbols") or ([symbol] if symbol else [])
            records.append({
                "title": item.get("title") or item.get("headline") or "",
                "summary": item.get("text") or item.get("snippet") or "",
                "content": item.get("content") or "",
                "news_sub_type": "PRESS_RELEASE",
                "source": item.get("site") or item.get("publisher") or "FMP Press Release",
                "publish_time": (
                    item.get("publishedDate") or item.get("published_date")
                    or item.get("date") or ""
                ),
                "related_securities": related,
                "url": item.get("url") or item.get("link") or "",
                "provider": "FMP",
            })
        return pd.DataFrame.from_records(records) if records else _empty_news_frame()

    def fetch_earnings_calendar(
        self,
        tickers: list[str],
        as_of: str,
        *,
        future_days: int = 45,
    ) -> list[dict]:
        start = date.fromisoformat(as_of)
        end = start + timedelta(days=future_days)
        payload = self._get(
            "earnings-calendar",
            {"from": start.isoformat(), "to": end.isoformat()},
        )
        if isinstance(payload, dict):
            payload = payload.get("data") or payload.get("results") or []
        if not isinstance(payload, list):
            raise NewsProviderError("FMP earnings-calendar response must be a list.")
        allowed = {ticker.strip().upper() for ticker in tickers}
        return [
            item for item in payload
            if isinstance(item, dict)
            and str(item.get("symbol") or "").upper() in allowed
        ]
