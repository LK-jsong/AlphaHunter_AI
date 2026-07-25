from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import time
import socket
from typing import Protocol
import pandas as pd

REQUIRED_COLUMNS = ["date", "open", "high", "low", "close", "volume"]

class MarketDataError(RuntimeError):
    pass

class MarketDataProvider(Protocol):
    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame: ...


def period_date_range(period: str, today: date | None = None) -> tuple[str, str]:
    """Convert the importer period syntax into OpenD's inclusive date range."""
    end = pd.Timestamp(today or date.today()).normalize()
    value = period.strip().lower()
    if value == "ytd":
        start = pd.Timestamp(year=end.year, month=1, day=1)
    elif value == "max":
        start = end - pd.DateOffset(years=20)
    else:
        import re

        match = re.fullmatch(r"(\d+)(d|mo|y)", value)
        if not match:
            raise MarketDataError(
                f"Unsupported period: {period}. Use Nd, Nmo, Ny, ytd, or max."
            )
        count = int(match.group(1))
        if count <= 0:
            raise MarketDataError("Period must be greater than zero.")
        unit = match.group(2)
        offset = {
            "d": pd.DateOffset(days=count),
            "mo": pd.DateOffset(months=count),
            "y": pd.DateOffset(years=count),
        }[unit]
        start = end - offset
    return start.date().isoformat(), end.date().isoformat()

def normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        raise MarketDataError("No market data returned.")
    result = df.copy()
    if not isinstance(result.index, pd.RangeIndex):
        result = result.reset_index()
    result.columns = [
        str(c[0] if isinstance(c, tuple) else c).strip().lower().replace(" ", "_")
        for c in result.columns
    ]
    result = result.rename(columns={
        "datetime": "date", "timestamp": "date",
        "adj_close": "adjusted_close", "adjclose": "adjusted_close"
    })
    missing = [c for c in REQUIRED_COLUMNS if c not in result.columns]
    if missing:
        raise MarketDataError(f"Missing required columns: {missing}")
    keep = REQUIRED_COLUMNS + (["adjusted_close"] if "adjusted_close" in result.columns else [])
    result = result[keep].copy()
    result["date"] = pd.to_datetime(result["date"], errors="coerce").dt.date.astype("string")
    for col in [c for c in keep if c != "date"]:
        result[col] = pd.to_numeric(result[col], errors="coerce")
    result = (result.dropna(subset=["date", "close", "volume"])
                    .drop_duplicates("date", keep="last")
                    .sort_values("date").reset_index(drop=True))
    if result.empty:
        raise MarketDataError("No valid rows remained.")
    return result

@dataclass
class YahooFinanceProvider:
    auto_adjust: bool = False
    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame:
        try:
            import yfinance as yf
            raw = yf.download(
                ticker, period=period, interval="1d",
                auto_adjust=self.auto_adjust, progress=False, threads=False
            )
        except Exception as exc:
            raise MarketDataError(f"Yahoo download failed for {ticker}: {exc}") from exc
        return normalize_ohlcv(raw)

@dataclass
class CsvProvider:
    csv_dir: Path
    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame:
        del period
        path = self.csv_dir / f"{ticker.upper()}.csv"
        if not path.exists():
            raise MarketDataError(f"CSV not found: {path}")
        return normalize_ohlcv(pd.read_csv(path))


@dataclass
class MoomooOpenDProvider:
    host: str = "127.0.0.1"
    port: int = 11111
    market: str = "US"
    adjustment: str = "qfq"
    page_size: int = 1000
    request_interval_seconds: float = 0.55
    _quote_ctx: object | None = field(default=None, init=False, repr=False)
    _last_request_started: float = field(default=0.0, init=False, repr=False)

    def __enter__(self):
        try:
            from moomoo import OpenQuoteContext
        except Exception as exc:
            raise MarketDataError(
                "moomoo-api is unavailable. Install it with: "
                "python -m pip install moomoo-api"
            ) from exc
        if self._quote_ctx is None:
            self._ensure_available()
            self._quote_ctx = OpenQuoteContext(host=self.host, port=int(self.port))
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False

    def close(self) -> None:
        if self._quote_ctx is not None:
            self._quote_ctx.close()
            self._quote_ctx = None

    def _code(self, ticker: str) -> str:
        value = ticker.strip().upper()
        if not value:
            raise MarketDataError("Ticker is empty.")
        return value if "." in value else f"{self.market.upper()}.{value}"

    def _ensure_available(self) -> None:
        try:
            with socket.create_connection((self.host, int(self.port)), timeout=3):
                return
        except OSError as exc:
            raise MarketDataError(
                f"OpenD is not listening at {self.host}:{self.port}. "
                "Start OpenD before scanning."
            ) from exc

    def screen_stocks(self, max_price: float | None = None) -> pd.DataFrame:
        """Return the complete OpenD stock-screener result for the configured market.

        Price is the only admission filter. Other fields are requested solely as
        scoring inputs and never remove a security from the candidate universe.
        """
        try:
            from moomoo import (
                AccumulateFilter, Market, OpenQuoteContext, RET_OK,
                SimpleFilter, StockField,
            )
        except Exception as exc:
            raise MarketDataError("moomoo-api is unavailable.") from exc

        market = getattr(Market, self.market.upper(), None)
        if market is None:
            raise MarketDataError(f"Unsupported moomoo market: {self.market}")

        price_filter = SimpleFilter()
        price_filter.stock_field = StockField.CUR_PRICE
        price_filter.is_no_filter = max_price is None
        if max_price is not None:
            price_filter.filter_max = float(max_price)

        filters = [price_filter]
        for field_name in (
            "MARKET_VAL", "VOLUME_RATIO", "PE_TTM",
            "CHANGE_RATE_BEGIN_YEAR",
            "CUR_PRICE_TO_HIGHEST52_WEEKS_RATIO",
            "CUR_PRICE_TO_LOWEST52_WEEKS_RATIO",
        ):
            item = SimpleFilter()
            item.stock_field = getattr(StockField, field_name)
            item.is_no_filter = True
            filters.append(item)
        turnover = AccumulateFilter()
        turnover.stock_field = StockField.TURNOVER
        turnover.days = 1
        turnover.is_no_filter = True
        filters.append(turnover)

        owns_context = self._quote_ctx is None
        records: list[dict] = []
        begin = 0
        rate_interval = max(self.request_interval_seconds, 3.1)
        rate_retries = 0
        try:
            if owns_context:
                self._ensure_available()
                self._quote_ctx = OpenQuoteContext(host=self.host, port=int(self.port))
            while True:
                wait_seconds = rate_interval - (
                    time.monotonic() - self._last_request_started
                )
                if wait_seconds > 0:
                    time.sleep(wait_seconds)
                self._last_request_started = time.monotonic()
                ret, payload = self._quote_ctx.get_stock_filter(
                    market, filter_list=filters, begin=begin, num=200
                )
                if ret != RET_OK:
                    message = str(payload)
                    if any(token in message for token in ("頻度", "频率", "too frequent")) and rate_retries < 3:
                        rate_retries += 1
                        time.sleep(31)
                        continue
                    raise MarketDataError(f"OpenD stock screener failed: {payload}")
                rate_retries = 0
                last_page, all_count, page = payload
                for item in page:
                    row = dict(item.__dict__)
                    row["turnover"] = row.pop(("turnover", 1), 0.0)
                    records.append(row)
                if last_page or not page:
                    break
                begin += len(page)
                if begin >= int(all_count):
                    break
        except MarketDataError:
            raise
        except Exception as exc:
            raise MarketDataError(
                f"Could not screen {self.market} stocks through OpenD at "
                f"{self.host}:{self.port}: {exc}"
            ) from exc
        finally:
            if owns_context:
                self.close()
        if not records:
            raise MarketDataError("OpenD stock screener returned no securities.")
        return pd.DataFrame.from_records(records)

    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame:
        try:
            from moomoo import AuType, KLType, OpenQuoteContext, RET_OK
        except Exception as exc:
            raise MarketDataError(
                "moomoo-api is unavailable. Install it with: "
                "python -m pip install moomoo-api"
            ) from exc

        adjustment = self.adjustment.strip().lower()
        autype_by_name = {
            "qfq": AuType.QFQ,
            "hfq": AuType.HFQ,
            "none": AuType.NONE,
        }
        if adjustment not in autype_by_name:
            raise MarketDataError(
                f"Unsupported moomoo adjustment: {self.adjustment}. "
                "Use qfq, hfq, or none."
            )

        start, end = period_date_range(period)
        code = self._code(ticker)
        pages: list[pd.DataFrame] = []
        page_req_key = None
        seen_keys: set[bytes] = set()
        owns_context = self._quote_ctx is None
        try:
            if owns_context:
                self._ensure_available()
                self._quote_ctx = OpenQuoteContext(host=self.host, port=int(self.port))
            quote_ctx = self._quote_ctx
            wait_seconds = self.request_interval_seconds - (
                time.monotonic() - self._last_request_started
            )
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            self._last_request_started = time.monotonic()
            while True:
                ret, data, next_key = quote_ctx.request_history_kline(
                    code,
                    start=start,
                    end=end,
                    ktype=KLType.K_DAY,
                    autype=autype_by_name[adjustment],
                    max_count=self.page_size,
                    page_req_key=page_req_key,
                )
                if ret != RET_OK:
                    raise MarketDataError(
                        f"OpenD history request failed for {code}: {data}"
                    )
                if isinstance(data, pd.DataFrame) and not data.empty:
                    pages.append(data)
                if next_key is None:
                    break
                if next_key in seen_keys:
                    raise MarketDataError(
                        f"OpenD returned a repeated page key for {code}."
                    )
                seen_keys.add(next_key)
                page_req_key = next_key
        except MarketDataError:
            raise
        except Exception as exc:
            raise MarketDataError(
                f"Could not retrieve {code} from OpenD at "
                f"{self.host}:{self.port}: {exc}"
            ) from exc
        finally:
            if owns_context:
                self.close()

        if not pages:
            raise MarketDataError(f"OpenD returned no market data for {code}.")
        raw = pd.concat(pages, ignore_index=True)
        raw = raw.rename(columns={"time_key": "date"})
        return normalize_ohlcv(raw)
