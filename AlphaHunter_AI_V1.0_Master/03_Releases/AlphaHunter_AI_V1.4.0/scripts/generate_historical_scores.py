from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.market_features import calculate_market_features, latest_feature_scores
from app.scoring import FeatureSet, calculate_scores


MODEL_VERSION = "market-rule-walkforward-v1"


def none(value):
    try:
        if value != value:
            return None
    except Exception:
        pass
    return float(value) if value is not None else None


def stock_frame(conn, stock_id: int) -> pd.DataFrame:
    rows = conn.execute(
        """
        SELECT trade_date AS date, open, high, low, close, adjusted_close, volume
        FROM stock_daily
        WHERE stock_id=?
        ORDER BY trade_date
        """,
        (stock_id,),
    ).fetchall()
    if not rows:
        return pd.DataFrame()
    return calculate_market_features(pd.DataFrame([dict(row) for row in rows]))


def upsert_score(conn, stock_id: int, score_date: str, features: FeatureSet, explanation: str) -> None:
    alpha, risk, net, rating = calculate_scores(features)
    conn.execute(
        """
        INSERT INTO score_daily(
            stock_id, score_date, volume_score, technical_score,
            alpha_score, risk_score, net_score, rating, explanation, model_version
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(stock_id, score_date) DO UPDATE SET
            volume_score=excluded.volume_score,
            technical_score=excluded.technical_score,
            alpha_score=excluded.alpha_score,
            risk_score=excluded.risk_score,
            net_score=excluded.net_score,
            rating=excluded.rating,
            explanation=excluded.explanation,
            model_version=excluded.model_version
        """,
        (
            stock_id,
            score_date,
            features.volume_score,
            features.technical_score,
            alpha,
            risk,
            net,
            rating,
            explanation,
            MODEL_VERSION,
        ),
    )


def upsert_feature(conn, stock_id: int, row: pd.Series, volume_trend_5d: float | None) -> None:
    conn.execute(
        """
        INSERT INTO stock_feature_daily(
            stock_id, trade_date, return_1d, return_5d, return_20d,
            volume_ratio_20d, volume_trend_5d, breakout_20d
        ) VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(stock_id, trade_date) DO UPDATE SET
            return_1d=excluded.return_1d,
            return_5d=excluded.return_5d,
            return_20d=excluded.return_20d,
            volume_ratio_20d=excluded.volume_ratio_20d,
            volume_trend_5d=excluded.volume_trend_5d,
            breakout_20d=excluded.breakout_20d
        """,
        (
            stock_id,
            str(row["date"]),
            none(row.get("return_1d")),
            none(row.get("return_5d")),
            none(row.get("return_20d")),
            none(row.get("volume_ratio_20d")),
            volume_trend_5d,
            int(row.get("breakout_20d") or 0),
        ),
    )


def upsert_components(conn, stock_id: int, score_date: str, features: FeatureSet) -> None:
    components = [
        ("VOLUME", features.volume_score, features.volume_score / 100, 0.20, features.volume_score * 0.20),
        ("TECHNICAL", features.technical_score, features.technical_score / 100, 0.15, features.technical_score * 0.15),
        ("LIQUIDITY_RISK", features.liquidity_risk, features.liquidity_risk / 100, -0.09, features.liquidity_risk * -0.09),
    ]
    conn.executemany(
        """
        INSERT INTO score_component(
            stock_id, score_date, model_version, component_name,
            raw_value, normalized_value, weight, points
        ) VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(stock_id, score_date, model_version, component_name) DO UPDATE SET
            raw_value=excluded.raw_value,
            normalized_value=excluded.normalized_value,
            weight=excluded.weight,
            points=excluded.points
        """,
        [(stock_id, score_date, MODEL_VERSION, *component) for component in components],
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end")
    parser.add_argument("--max-price", type=float, default=100.0)
    parser.add_argument("--min-lookback", type=int, default=20)
    args = parser.parse_args()

    written = 0
    skipped_price = 0
    with get_connection() as conn:
        stocks = conn.execute(
            "SELECT stock_id, ticker FROM stock_master WHERE is_active=1 ORDER BY ticker"
        ).fetchall()
        for stock in stocks:
            df = stock_frame(conn, stock["stock_id"])
            if df.empty:
                continue
            df = df[(df["date"] >= args.start) & (df["date"] <= (args.end or "9999-12-31"))].reset_index(drop=True)
            if len(df) < args.min_lookback:
                print(f"[SKIP] {stock['ticker']}: fewer than {args.min_lookback} rows")
                continue
            for i in range(args.min_lookback - 1, len(df)):
                window = df.iloc[: i + 1].copy()
                latest = window.iloc[-1]
                if float(latest["close"] or 0) > args.max_price:
                    skipped_price += 1
                    continue
                metrics = latest_feature_scores(window)
                features = FeatureSet(
                    volume_score=metrics["volume_score"],
                    technical_score=metrics["technical_score"],
                    liquidity_risk=metrics["liquidity_risk"],
                )
                prior = window["volume"].iloc[:-5].tail(20).mean() if len(window) > 5 else None
                trend = None
                if prior and prior == prior and prior != 0:
                    trend = float(window["volume"].tail(5).mean() / prior)
                score_date = str(latest["date"])
                upsert_feature(conn, stock["stock_id"], latest, trend)
                upsert_score(
                    conn,
                    stock["stock_id"],
                    score_date,
                    features,
                    (
                        f"Walk-forward market score: volume={features.volume_score:.1f}, "
                        f"technical={features.technical_score:.1f}, "
                        f"liquidity risk={features.liquidity_risk:.1f}."
                    ),
                )
                upsert_components(conn, stock["stock_id"], score_date, features)
                written += 1
            print(f"[OK] {stock['ticker']}: {len(df)} rows scanned")

    print(f"[DONE] historical scores written={written}, skipped_price={skipped_price}")


if __name__ == "__main__":
    main()
