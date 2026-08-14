from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import time
import socket
from typing import Callable, Protocol
import pandas as pd

REQUIRED_COLUMNS = ["date", "open", "high", "low", "close", "volume"]
US_TRADABLE_EXCHANGES = {"US_NASDAQ", "US_NYSE", "US_AMEX"}
SNAPSHOT_BATCH_SIZE = 400
OWNER_PLATE_BATCH_SIZE = 200

class MarketDataError(RuntimeError):
    pass


class OperationCancelled(RuntimeError):
    """Raised when a running scan is cancelled by the user."""


def _raise_if_cancelled(cancel_check: Callable[[], bool] | None) -> None:
    if cancel_check and cancel_check():
        raise OperationCancelled("Scan cancelled by user.")


def _cooperative_sleep(
    seconds: float, cancel_check: Callable[[], bool] | None
) -> None:
    deadline = time.monotonic() + max(0.0, seconds)
    while True:
        _raise_if_cancelled(cancel_check)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.25))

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
        # Yahoo uses a dash for US share classes (for example PBR-A), while
        # the project/OpenD master uses a dot (PBR.A).
        yahoo_ticker = ticker.strip().upper().replace(".", "-")
        try:
            import yfinance as yf
            raw = yf.download(
                yahoo_ticker, period=period, interval="1d",
                auto_adjust=self.auto_adjust, progress=False, threads=False
            )
        except Exception as exc:
            raise MarketDataError(
                f"Yahoo download failed for {ticker}: {exc}"
            ) from exc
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
    connect_timeout_seconds: float = 20.0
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
            self._open_quote_context(OpenQuoteContext)
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False

    def close(self) -> None:
        if self._quote_ctx is not None:
            self._quote_ctx.close()
            self._quote_ctx = None

    def _configure_context_timeout(self) -> None:
        setter = getattr(self._quote_ctx, "set_sync_query_connect_timeout", None)
        if callable(setter):
            setter(max(1.0, float(self.connect_timeout_seconds)))

    def _open_quote_context(self, context_class) -> None:
        try:
            self._quote_ctx = context_class(
                host=self.host,
                port=int(self.port),
                is_async_connect=True,
            )
        except TypeError:
            # Keep compatibility with injected/older SDK context classes.
            self._quote_ctx = context_class(host=self.host, port=int(self.port))
        self._configure_context_timeout()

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

    def screen_stocks(
        self,
        max_price: float | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> pd.DataFrame:
        """Return the complete OpenD stock-screener result for the configured market.

        Price is the user-configured filter. OTC, delisted, suspended, and other
        non-normal securities are removed before this method returns.
        """
        try:
            from moomoo import (
                AccumulateFilter, Market, OpenQuoteContext, RET_OK,
                SecurityType, SimpleFilter, StockField,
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
            _raise_if_cancelled(cancel_check)
            if owns_context:
                self._ensure_available()
            self._open_quote_context(OpenQuoteContext)
            while True:
                _raise_if_cancelled(cancel_check)
                wait_seconds = rate_interval - (
                    time.monotonic() - self._last_request_started
                )
                if wait_seconds > 0:
                    _cooperative_sleep(wait_seconds, cancel_check)
                _raise_if_cancelled(cancel_check)
                self._last_request_started = time.monotonic()
                ret, payload = self._quote_ctx.get_stock_filter(
                    market, filter_list=filters, begin=begin, num=200
                )
                if ret != RET_OK:
                    message = str(payload)
                    if any(token in message for token in ("頻度", "频率", "too frequent")) and rate_retries < 3:
                        rate_retries += 1
                        _cooperative_sleep(31, cancel_check)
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

            _raise_if_cancelled(cancel_check)
            ret, basic_info = self._quote_ctx.get_stock_basicinfo(
                market,
                SecurityType.STOCK,
            )
            if ret != RET_OK:
                raise MarketDataError(
                    f"OpenD security master request failed: {basic_info}"
                )
            required_basic_columns = {"code", "exchange_type", "delisting"}
            if not required_basic_columns.issubset(basic_info.columns):
                missing = sorted(required_basic_columns - set(basic_info.columns))
                raise MarketDataError(
                    f"OpenD security master omitted required fields: {missing}"
                )

            basic_by_code = {
                str(row["code"]): row
                for _, row in basic_info.iterrows()
                if str(row["exchange_type"]) in US_TRADABLE_EXCHANGES
                and not bool(row["delisting"])
            }
            eligible_records = [
                row for row in records
                if str(row.get("stock_code", "")) in basic_by_code
            ]
            codes = [str(row["stock_code"]) for row in eligible_records]
            snapshot_by_code: dict[str, object] = {}
            for start in range(0, len(codes), SNAPSHOT_BATCH_SIZE):
                _raise_if_cancelled(cancel_check)
                batch = codes[start:start + SNAPSHOT_BATCH_SIZE]
                ret, snapshots = self._quote_ctx.get_market_snapshot(batch)
                if ret != RET_OK:
                    raise MarketDataError(
                        f"OpenD trading-status request failed: {snapshots}"
                    )
                if not {"code", "sec_status", "suspension"}.issubset(
                    snapshots.columns
                ):
                    raise MarketDataError(
                        "OpenD trading-status response omitted required fields."
                    )
                snapshot_by_code.update(
                    (str(row["code"]), row)
                    for _, row in snapshots.iterrows()
                )

            tradable_records: list[dict] = []
            for row in eligible_records:
                code = str(row["stock_code"])
                snapshot = snapshot_by_code.get(code)
                if snapshot is None:
                    continue
                suspended = str(snapshot["suspension"]).strip().lower() in {
                    "1", "true", "yes",
                }
                if str(snapshot["sec_status"]).upper() != "NORMAL" or suspended:
                    continue
                row["exchange_type"] = str(basic_by_code[code]["exchange_type"])
                row["sec_status"] = str(snapshot["sec_status"])
                for source_name, target_name in (
                    ("prev_close_price", "previous_close"),
                    ("open_price", "snapshot_open"),
                    ("high_price", "snapshot_high"),
                    ("low_price", "snapshot_low"),
                    ("volume", "snapshot_volume"),
                    ("turnover", "snapshot_turnover"),
                    ("update_time", "snapshot_time"),
                ):
                    if source_name in snapshots.columns:
                        row[target_name] = snapshot[source_name]
                tradable_records.append(row)
            records = tradable_records
        except (MarketDataError, OperationCancelled):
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
            raise MarketDataError(
                "OpenD stock screener returned no tradable securities."
            )
        return pd.DataFrame.from_records(records)

    def fetch_industries(
        self,
        codes: list[str],
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, str]:
        """Return OpenD industry-plate names keyed by normalized stock code."""
        normalized_codes = list(dict.fromkeys(
            self._code(code) for code in codes if str(code).strip()
        ))
        if not normalized_codes:
            return {}
        try:
            from moomoo import OpenQuoteContext, RET_OK
        except Exception as exc:
            raise MarketDataError("moomoo-api is unavailable.") from exc

        owns_context = self._quote_ctx is None
        industries: dict[str, str] = {}
        try:
            _raise_if_cancelled(cancel_check)
            if owns_context:
                self._ensure_available()
            self._open_quote_context(OpenQuoteContext)
            for start in range(0, len(normalized_codes), OWNER_PLATE_BATCH_SIZE):
                _raise_if_cancelled(cancel_check)
                batch = normalized_codes[start:start + OWNER_PLATE_BATCH_SIZE]
                wait_seconds = 3.1 - (time.monotonic() - self._last_request_started)
                if wait_seconds > 0:
                    _cooperative_sleep(wait_seconds, cancel_check)
                self._last_request_started = time.monotonic()
                ret, payload = self._quote_ctx.get_owner_plate(batch)
                if ret != RET_OK:
                    raise MarketDataError(
                        f"OpenD industry request failed: {payload}"
                    )
                required = {"code", "plate_name", "plate_type"}
                if not required.issubset(payload.columns):
                    missing = sorted(required - set(payload.columns))
                    raise MarketDataError(
                        f"OpenD industry response omitted required fields: {missing}"
                    )
                for _, row in payload.iterrows():
                    plate_type = str(row["plate_type"]).strip().upper()
                    if not plate_type.endswith("INDUSTRY"):
                        continue
                    code = str(row["code"]).strip().upper()
                    plate_name = str(row["plate_name"]).strip()
                    if code and plate_name and code not in industries:
                        industries[code] = plate_name
        except (MarketDataError, OperationCancelled):
            raise
        except Exception as exc:
            raise MarketDataError(
                f"Could not retrieve industries through OpenD at "
                f"{self.host}:{self.port}: {exc}"
            ) from exc
        finally:
            if owns_context:
                self.close()
        return industries

    def search_news(self, keyword: str, max_count: int = 100) -> pd.DataFrame:
        """Search OpenD news and notices for one candidate ticker."""
        if not keyword.strip():
            raise MarketDataError("News search keyword is empty.")
        if max_count < 1 or max_count > 100:
            raise MarketDataError("OpenD news max_count must be between 1 and 100.")
        try:
            from moomoo import NewsSubType, OpenQuoteContext, RET_OK
        except (ImportError, AttributeError) as exc:
            raise MarketDataError(
                "OpenD news search requires moomoo-api 10.8 or later. "
                "Run: python -m pip install --upgrade \"moomoo-api>=10.8,<11\""
            ) from exc

        owns_context = self._quote_ctx is None
        try:
            if owns_context:
                self._ensure_available()
            self._open_quote_context(OpenQuoteContext)
            wait_seconds = max(self.request_interval_seconds, 3.1) - (
                time.monotonic() - self._last_request_started
            )
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            self._last_request_started = time.monotonic()
            if not hasattr(self._quote_ctx, "get_search_news"):
                raise MarketDataError(
                    "The installed moomoo-api does not support news search; "
                    "upgrade it to version 10.8 or later."
                )
            ret, data = self._quote_ctx.get_search_news(
                keyword.strip(),
                max_count=max_count,
                news_sub_type=NewsSubType.ALL,
            )
            if ret != RET_OK:
                raise MarketDataError(
                    f"OpenD news search failed for {keyword}: {data}"
                )
            if not isinstance(data, pd.DataFrame):
                raise MarketDataError(
                    f"OpenD news search returned an invalid response for {keyword}."
                )
            required = {
                "title", "news_sub_type", "source", "publish_time",
                "related_securities", "url",
            }
            if not required.issubset(data.columns):
                missing = sorted(required - set(data.columns))
                raise MarketDataError(
                    f"OpenD news response omitted fields: {missing}"
                )
            return data.copy()
        except MarketDataError:
            raise
        except Exception as exc:
            raise MarketDataError(
                f"Could not search OpenD news for {keyword}: {exc}"
            ) from exc
        finally:
            if owns_context:
                self.close()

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
            self._open_quote_context(OpenQuoteContext)
            quote_ctx = self._quote_ctx
            # OpenD history quota is stricter than snapshot requests. Keep a
            # conservative one-request-per-second floor across tickers.
            history_interval = max(self.request_interval_seconds, 1.05)
            wait_seconds = history_interval - (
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
