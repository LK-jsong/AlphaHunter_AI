from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
import sqlite3

from app.config import settings
from app.market_data import MoomooOpenDProvider
from app.scoring import FeatureSet, calculate_scores, clamp


@dataclass(frozen=True)
class UniverseSyncResult:
    received: int
    saved: int


def _value(row, name: str, default: float = 0.0) -> float:
    try:
        value = float(row.get(name, default))
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def _features(row) -> FeatureSet:
    market_cap = max(0.0, _value(row, "market_val"))
    volume_ratio = max(0.0, _value(row, "volume_ratio"))
    ytd = _value(row, "change_rate_begin_year")
    high_ratio = _value(row, "cur_price_to_highest52_weeks_ratio")
    low_ratio = _value(row, "cur_price_to_lowest52_weeks_ratio")
    pe = _value(row, "pe_ttm")
    turnover = max(0.0, _value(row, "turnover"))

    volume_score = clamp(35 + volume_ratio * 22)
    technical_score = clamp(50 + ytd * 0.7 + low_ratio * 0.15 + high_ratio * 0.10)
    float_score = clamp(25 + math.log10(max(market_cap, 1)) * 7)
    fundamental_score = 55 if 0 < pe <= 35 else 42 if pe > 0 else 35
    liquidity_risk = 15 if turnover >= 10_000_000 else 35 if turnover >= 1_000_000 else 60 if turnover > 0 else 75
    cash_risk = 25 if market_cap >= 1_000_000_000 else 45 if market_cap >= 100_000_000 else 65
    return FeatureSet(
        news_score=50,
        event_continuity_score=50,
        volume_score=volume_score,
        float_score=float_score,
        insider_score=45,
        technical_score=technical_score,
        fundamental_score=fundamental_score,
        social_score=45,
        option_score=40,
        dilution_risk=35,
        delisting_risk=15,
        liquidity_risk=liquidity_risk,
        cash_risk=cash_risk,
    )


def sync_us_universe(
    conn: sqlite3.Connection,
    max_price: float | None,
    as_of: str | None = None,
) -> UniverseSyncResult:
    as_of = as_of or date.today().isoformat()
    provider = MoomooOpenDProvider(
        host=settings.moomoo_host,
        port=settings.moomoo_port,
        market="US",
        request_interval_seconds=settings.moomoo_request_interval_seconds,
    )
    frame = provider.screen_stocks(max_price=max_price)
    saved = 0
    for _, row in frame.iterrows():
        code = str(row.get("stock_code", ""))
        ticker = code.split(".", 1)[-1].strip().upper()
        price = _value(row, "cur_price")
        if not ticker or price <= 0:
            continue
        name = str(row.get("stock_name") or ticker)
        market_cap = max(0.0, _value(row, "market_val"))
        turnover = max(0.0, _value(row, "turnover"))
        volume_ratio = max(0.0, _value(row, "volume_ratio"))
        conn.execute(
            """
            INSERT INTO stock_master(
                ticker, company_name, exchange, security_type, currency,
                market_cap_usd, is_active
            ) VALUES(?,?,?,'COMMON','USD',?,1)
            ON CONFLICT(ticker) DO UPDATE SET
                company_name=excluded.company_name,
                exchange=excluded.exchange,
                market_cap_usd=excluded.market_cap_usd,
                is_active=1,
                updated_at=CURRENT_TIMESTAMP
            """,
            (ticker, name, "US", market_cap),
        )
        stock_id = conn.execute(
            "SELECT stock_id FROM stock_master WHERE ticker=?", (ticker,)
        ).fetchone()["stock_id"]
        conn.execute(
            """
            INSERT INTO stock_daily(
                stock_id, trade_date, open, high, low, close, adjusted_close,
                volume, dollar_volume, volume_ratio_20d, data_source
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(stock_id, trade_date) DO UPDATE SET
                close=excluded.close,
                adjusted_close=excluded.adjusted_close,
                dollar_volume=excluded.dollar_volume,
                volume_ratio_20d=excluded.volume_ratio_20d,
                data_source=excluded.data_source
            """,
            (stock_id, as_of, price, price, price, price, price, 0, turnover, volume_ratio, "moomoo-opend-screener"),
        )
        features = _features(row)
        alpha, risk, net, rating = calculate_scores(features)
        explanation = (
            "OpenD US universe: price-only admission; "
            f"volume={features.volume_score:.1f}, technical={features.technical_score:.1f}."
        )
        conn.execute(
            """
            INSERT INTO score_daily(
                stock_id, score_date, news_score, event_continuity_score,
                volume_score, float_score, insider_score, technical_score,
                fundamental_score, social_score, option_score, alpha_score,
                risk_score, net_score, rating, explanation, model_version
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(stock_id, score_date) DO UPDATE SET
                volume_score=excluded.volume_score,
                float_score=excluded.float_score,
                technical_score=excluded.technical_score,
                fundamental_score=excluded.fundamental_score,
                alpha_score=excluded.alpha_score,
                risk_score=excluded.risk_score,
                net_score=excluded.net_score,
                rating=excluded.rating,
                explanation=excluded.explanation,
                model_version=excluded.model_version
            """,
            (
                stock_id, as_of, features.news_score,
                features.event_continuity_score, features.volume_score,
                features.float_score, features.insider_score,
                features.technical_score, features.fundamental_score,
                features.social_score, features.option_score, alpha, risk, net,
                rating, explanation, "moomoo-universe-v1",
            ),
        )
        saved += 1
    return UniverseSyncResult(received=len(frame), saved=saved)
