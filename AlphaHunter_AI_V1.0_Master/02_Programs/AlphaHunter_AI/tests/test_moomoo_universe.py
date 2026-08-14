from pathlib import Path
import sqlite3

import pandas as pd

from app.moomoo_universe import sync_us_universe


ROOT = Path(__file__).resolve().parents[1]


def connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def test_sync_deactivates_previously_screened_restricted_stock(monkeypatch):
    conn = connection()
    old_id = conn.execute(
        "INSERT INTO stock_master(ticker, exchange, is_active) VALUES('OTCOLD', 'US', 1)"
    ).lastrowid
    conn.execute(
        """
        INSERT INTO stock_daily(
            stock_id, trade_date, close, dollar_volume, data_source
        ) VALUES(?, '2026-07-26', 2, 1000, 'moomoo-opend-screener')
        """,
        (old_id,),
    )

    class Provider:
        def __init__(self, **kwargs):
            pass

        def screen_stocks(self, max_price=None):
            return pd.DataFrame([{
                "stock_code": "US.GOOD",
                "stock_name": "Good Inc",
                "cur_price": 8,
                "market_val": 2_000_000,
                "turnover": 200_000,
                "volume_ratio": 1,
                "change_rate_begin_year": 0,
                "cur_price_to_highest52_weeks_ratio": 0,
                "cur_price_to_lowest52_weeks_ratio": 0,
                "pe_ttm": 10,
                "exchange_type": "US_NASDAQ",
                "sec_status": "NORMAL",
            }])

        def fetch_industries(self, codes):
            assert codes == ["US.GOOD"]
            return {"US.GOOD": "Banks"}

    monkeypatch.setattr("app.moomoo_universe.MoomooOpenDProvider", Provider)

    result = sync_us_universe(conn, max_price=10, as_of="2026-07-27")

    assert result.received == 1
    assert result.saved == 1
    assert conn.execute(
        "SELECT is_active FROM stock_master WHERE ticker='OTCOLD'"
    ).fetchone()[0] == 0
    good = conn.execute(
        "SELECT exchange, industry, is_active FROM stock_master WHERE ticker='GOOD'"
    ).fetchone()
    assert dict(good) == {
        "exchange": "NASDAQ", "industry": "Banks", "is_active": 1,
    }
    snapshot = conn.execute(
        """
        SELECT quote_date, price, dollar_volume, volume_ratio, data_source
        FROM market_snapshot ms
        JOIN stock_master sm ON sm.stock_id=ms.stock_id
        WHERE sm.ticker='GOOD'
        """
    ).fetchone()
    assert dict(snapshot) == {
        "quote_date": "2026-07-27",
        "price": 8.0,
        "dollar_volume": 200_000.0,
        "volume_ratio": 1.0,
        "data_source": "moomoo-opend-screener",
    }
    assert conn.execute(
        """
        SELECT COUNT(*) FROM stock_daily sd
        JOIN stock_master sm ON sm.stock_id=sd.stock_id
        WHERE sm.ticker='GOOD'
        """
    ).fetchone()[0] == 0
