import argparse
from datetime import date, datetime, timezone
from pathlib import Path
import sys, pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection
from app.market_features import latest_feature_scores
from app.scoring import FeatureSet, calculate_scores

RATING_RANK = {
    "IGNORE": 0,
    "WATCH": 1,
    "TRIAL": 2,
    "FOCUS": 3,
    "CONFIRMED": 4,
    "HIGH_RISK": -1,
}


def none(v):
    try:
        if v != v:
            return None
    except Exception:
        pass
    return float(v) if v is not None else None


def upsert_latest_feature(conn, stock_id: int, df: pd.DataFrame) -> None:
    latest = df.iloc[-1]
    last5 = df["volume"].tail(5).mean()
    prior20 = df["volume"].iloc[:-5].tail(20).mean() if len(df) > 5 else None
    volume_trend_5d = None
    if prior20 and prior20 == prior20 and prior20 != 0:
        volume_trend_5d = float(last5 / prior20)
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
            str(latest["date"]),
            none(latest.get("return_1d")),
            none(latest.get("return_5d")),
            none(latest.get("return_20d")),
            none(latest.get("volume_ratio_20d")),
            volume_trend_5d,
            int(latest.get("breakout_20d") or 0),
        ),
    )


def upsert_score_components(
    conn,
    stock_id: int,
    score_date: str,
    model_version: str,
    features: FeatureSet,
) -> None:
    components = [
        ("VOLUME", features.volume_score, features.volume_score / 100, 0.20, features.volume_score * 0.20,
         "20-day relative volume contribution."),
        ("TECHNICAL", features.technical_score, features.technical_score / 100, 0.15, features.technical_score * 0.15,
         "Momentum and breakout contribution."),
        ("LIQUIDITY_RISK", features.liquidity_risk, features.liquidity_risk / 100, -0.09, features.liquidity_risk * -0.09,
         "Liquidity risk penalty."),
    ]
    conn.executemany(
        """
        INSERT INTO score_component(
            stock_id, score_date, model_version, component_name,
            raw_value, normalized_value, weight, points, explanation
        ) VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(stock_id, score_date, model_version, component_name) DO UPDATE SET
            raw_value=excluded.raw_value,
            normalized_value=excluded.normalized_value,
            weight=excluded.weight,
            points=excluded.points,
            explanation=excluded.explanation
        """,
        [(stock_id, score_date, model_version, *component) for component in components],
    )


def upsert_signal_history(
    conn,
    stock_id: int,
    score_date: str,
    trade_date: str,
    previous_rating: str | None,
    rating: str,
    close_price: float | None,
    model_version: str,
) -> None:
    if rating == "IGNORE" and previous_rating in {None, "IGNORE"}:
        return
    previous_rank = RATING_RANK.get(previous_rating or "IGNORE", 0)
    current_rank = RATING_RANK.get(rating, 0)
    if previous_rating and current_rank < previous_rank:
        signal_type = "DOWNGRADE"
    elif previous_rating and current_rank > previous_rank:
        signal_type = "UPGRADE"
    elif rating in {"WATCH", "TRIAL", "FOCUS", "CONFIRMED"}:
        signal_type = "NEW_TOP20"
    else:
        signal_type = "RISK_ALERT"
    conn.execute(
        """
        INSERT INTO signal_history(
            stock_id, signal_time, trade_date, signal_type, from_rating, to_rating,
            score_date, model_version, entry_reference_price, status
        ) VALUES(?,?,?,?,?,?,?,?,?,'OPEN')
        ON CONFLICT(stock_id, trade_date, signal_type, model_version) DO UPDATE SET
            signal_time=excluded.signal_time,
            from_rating=excluded.from_rating,
            to_rating=excluded.to_rating,
            score_date=excluded.score_date,
            entry_reference_price=excluded.entry_reference_price
        """,
        (
            stock_id,
            datetime.now(timezone.utc).isoformat(),
            trade_date,
            signal_type,
            previous_rating,
            rating,
            score_date,
            model_version,
            close_price,
        ),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scan-targets",
        action="store_true",
        help="Evaluate only stocks in the persistent scan target list.",
    )
    args = parser.parse_args()
    today = date.today().isoformat()
    model_version = "market-rule-v2"
    with get_connection() as conn:
        if args.scan_targets:
            stocks = conn.execute(
                """
                SELECT sm.stock_id, sm.ticker
                FROM scan_target st
                JOIN stock_master sm ON sm.stock_id=st.stock_id
                WHERE sm.is_active=1
                ORDER BY sm.ticker
                """
            ).fetchall()
        else:
            stocks = conn.execute(
                "SELECT stock_id,ticker FROM stock_master WHERE is_active=1 ORDER BY ticker"
            ).fetchall()
        for s in stocks:
            rows = conn.execute("""SELECT trade_date AS date,open,high,low,close,adjusted_close,volume,
              dollar_volume,volume_ratio_20d,return_1d,return_5d,return_20d,breakout_20d
              FROM stock_daily WHERE stock_id=? ORDER BY trade_date""", (s["stock_id"],)).fetchall()
            if len(rows) < 20:
                print(f"[SKIP] {s['ticker']}: fewer than 20 rows")
                continue
            df = pd.DataFrame([dict(x) for x in rows])
            upsert_latest_feature(conn, s["stock_id"], df)
            m = latest_feature_scores(pd.DataFrame([dict(x) for x in rows]))
            f = FeatureSet(volume_score=m["volume_score"], technical_score=m["technical_score"],
                           liquidity_risk=m["liquidity_risk"])
            alpha, risk, net, rating = calculate_scores(f)
            explanation = f"Market V2: volume={f.volume_score:.1f}, technical={f.technical_score:.1f}, liquidity risk={f.liquidity_risk:.1f}."
            previous = conn.execute(
                """
                SELECT rating FROM score_daily
                WHERE stock_id=? AND score_date < ?
                ORDER BY score_date DESC
                LIMIT 1
                """,
                (s["stock_id"], today),
            ).fetchone()
            previous_rating = previous["rating"] if previous else None
            conn.execute("""INSERT INTO score_daily(stock_id,score_date,volume_score,technical_score,
              alpha_score,risk_score,net_score,rating,explanation,model_version)
              VALUES(?,?,?,?,?,?,?,?,?,'market-rule-v2')
              ON CONFLICT(stock_id,score_date) DO UPDATE SET
              volume_score=excluded.volume_score,technical_score=excluded.technical_score,
              alpha_score=excluded.alpha_score,risk_score=excluded.risk_score,
              net_score=excluded.net_score,rating=excluded.rating,
              explanation=excluded.explanation,model_version=excluded.model_version""",
              (s["stock_id"], today, f.volume_score, f.technical_score, alpha, risk, net, rating, explanation))
            upsert_score_components(conn, s["stock_id"], today, model_version, f)
            latest = df.iloc[-1]
            upsert_signal_history(
                conn,
                s["stock_id"],
                today,
                str(latest["date"]),
                previous_rating,
                rating,
                none(latest.get("close")),
                model_version,
            )
            print(f"[OK] {s['ticker']}: Net={net} {rating}")

if __name__ == "__main__":
    main()
