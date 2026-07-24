from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
import pandas as pd

REQUIRED_COLUMNS = ["date", "open", "high", "low", "close", "volume"]

class MarketDataError(RuntimeError):
    pass

class MarketDataProvider(Protocol):
    def history(self, ticker: str, period: str = "6mo") -> pd.DataFrame: ...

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
