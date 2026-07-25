from __future__ import annotations
import argparse, sys
from contextlib import nullcontext
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection
from app.config import settings
from app.market_data import (
    CsvProvider,
    MarketDataError,
    MoomooOpenDProvider,
    YahooFinanceProvider,
)
from app.market_features import calculate_market_features

def none(v):
    try:
        if v != v: return None
    except Exception:
        pass
    return float(v) if v is not None else None

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", action="append")
    p.add_argument("--all-active", action="store_true")
    p.add_argument(
        "--provider",
        choices=["moomoo", "yahoo", "csv"],
        default=settings.market_data_provider,
    )
    p.add_argument("--csv-dir", default="data/csv")
    p.add_argument("--period", default="6mo")
    p.add_argument("--moomoo-host", default=settings.moomoo_host)
    p.add_argument("--moomoo-port", type=int, default=settings.moomoo_port)
    p.add_argument("--moomoo-market", default=settings.moomoo_market)
    p.add_argument(
        "--moomoo-adjustment",
        choices=["qfq", "hfq", "none"],
        default=settings.moomoo_adjustment,
    )
    a = p.parse_args()
    if a.ticker:
        tickers = sorted({x.upper() for x in a.ticker})
    elif a.all_active:
        with get_connection() as conn:
            tickers = [r["ticker"] for r in conn.execute("SELECT ticker FROM stock_master WHERE is_active=1")]
    else:
        raise SystemExit("Specify --ticker or --all-active")
    if a.provider == "moomoo":
        provider = MoomooOpenDProvider(
            host=a.moomoo_host,
            port=a.moomoo_port,
            market=a.moomoo_market,
            adjustment=a.moomoo_adjustment,
            request_interval_seconds=settings.moomoo_request_interval_seconds,
        )
    elif a.provider == "yahoo":
        provider = YahooFinanceProvider()
    else:
        provider = CsvProvider(ROOT / a.csv_dir)
    provider_context = (
        provider if isinstance(provider, MoomooOpenDProvider) else nullcontext(provider)
    )
    with provider_context:
        for ticker in tickers:
            try:
                df = calculate_market_features(provider.history(ticker, a.period))
            except MarketDataError as exc:
                print(f"[ERROR] {ticker}: {exc}")
                continue
            with get_connection() as conn:
                stock = conn.execute("SELECT stock_id FROM stock_master WHERE ticker=?", (ticker,)).fetchone()
                if not stock:
                    print(f"[SKIP] {ticker}: not in stock_master")
                    continue
                rows = []
                for _, r in df.iterrows():
                    rows.append((stock["stock_id"], str(r["date"]), none(r.get("open")), none(r.get("high")),
                                 none(r.get("low")), none(r.get("close")), none(r.get("adjusted_close")),
                                 none(r.get("volume")), none(r.get("dollar_volume")), none(r.get("volume_ratio_20d")),
                                 none(r.get("return_1d")), none(r.get("return_5d")), none(r.get("return_20d")),
                                 int(r.get("breakout_20d", 0)), a.provider))
                conn.executemany("""
                INSERT INTO stock_daily(stock_id,trade_date,open,high,low,close,adjusted_close,volume,dollar_volume,
                  volume_ratio_20d,return_1d,return_5d,return_20d,breakout_20d,data_source)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(stock_id,trade_date) DO UPDATE SET
                  open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,
                  adjusted_close=excluded.adjusted_close,volume=excluded.volume,dollar_volume=excluded.dollar_volume,
                  volume_ratio_20d=excluded.volume_ratio_20d,return_1d=excluded.return_1d,
                  return_5d=excluded.return_5d,return_20d=excluded.return_20d,
                  breakout_20d=excluded.breakout_20d,data_source=excluded.data_source
                """, rows)
            print(f"[OK] {ticker}: {len(rows)} rows")

if __name__ == "__main__":
    main()
