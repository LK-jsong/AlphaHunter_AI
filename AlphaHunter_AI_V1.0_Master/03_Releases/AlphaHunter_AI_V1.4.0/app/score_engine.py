from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
import sqlite3

import pandas as pd

from app.market_features import calculate_market_features, latest_feature_scores
from app.scoring import (
    FeatureSet,
    RISK_WEIGHTS,
    WEIGHTS,
    calculate_available_scores,
    clamp,
)


MODEL_VERSION = "score-fusion-v3"


@dataclass(frozen=True)
class ScoreResult:
    stock_id: int
    score_date: str
    alpha_score: float
    risk_score: float
    net_score: float
    rating: str
    alpha_coverage: float
    risk_coverage: float


def _news(conn: sqlite3.Connection, stock_id: int, as_of: str):
    rows = conn.execute(
        """SELECT published_at,sentiment,relevance_score,source_name FROM news_item
           WHERE stock_id=? AND date(published_at) BETWEEN date(?,'-6 days') AND date(?)""",
        (stock_id, as_of, as_of),
    ).fetchall()
    rows = [row for row in rows if float(row["relevance_score"] or 0) > 0]
    if not rows:
        return None, "直近7日間の重要ニュースなし"
    cutoff = date.fromisoformat(as_of)
    weighted = total = 0.0
    for row in rows:
        published = date.fromisoformat(str(row["published_at"])[:10])
        freshness = 0.5 ** (max(0, (cutoff - published).days) / 3.5)
        weight = freshness * float(row["relevance_score"] or 0)
        weighted += float(row["sentiment"] or 0) * weight
        total += weight
    if total <= 0:
        return None, "ニュースの方向性を算定不能"
    coverage = min(1.0, math.log1p(len(rows)) / math.log(6))
    value = round(clamp(50 + 50 * weighted / total * coverage), 2)
    return value, f"直近7日間の重要ニュース{len(rows)}件を関連度・鮮度で集約"


def _events(conn: sqlite3.Connection, stock_id: int, as_of: str):
    rows = conn.execute(
        """SELECT event_code,COUNT(DISTINCT date(available_time)) occurrence_days,
                  AVG(signed_score) average_score
           FROM event_intelligence
           WHERE stock_id=? AND date(available_time) BETWEEN date(?,'-29 days') AND date(?)
             AND review_status<>'REVIEW_REQUIRED'
           GROUP BY event_code""",
        (stock_id, as_of, as_of),
    ).fetchall()
    if not rows:
        return None, "直近30日間の分類済みイベントなし"
    strongest = max(rows, key=lambda row: (int(row["occurrence_days"]), abs(float(row["average_score"] or 0))))
    days = int(strongest["occurrence_days"])
    average = float(strongest["average_score"] or 0)
    persistence = min(1.0, max(0, days - 1) / 3)
    value = clamp(50 + 50 * (1 if average > 0 else -1 if average < 0 else 0)
                  * min(1.0, abs(average) / 100) * (0.2 + 0.8 * persistence))
    return round(value, 2), f"30日間の{strongest['event_code']}を{days}日で確認"


def _insider(conn: sqlite3.Connection, stock_id: int, as_of: str):
    rows = conn.execute(
        """SELECT transaction_code,acquired_disposed,transaction_value
           FROM sec_form4_transaction
           WHERE stock_id=? AND date(transaction_date) BETWEEN date(?,'-89 days') AND date(?)""",
        (stock_id, as_of, as_of),
    ).fetchall()
    if not rows:
        return None, "90日間のForm 4取引なし"
    buy = sell = 0.0
    for row in rows:
        value = abs(float(row["transaction_value"] or 0))
        acquired = row["acquired_disposed"] == "A" or row["transaction_code"] == "P"
        if acquired:
            buy += value or 1.0
        else:
            sell += value or 1.0
    score = round(clamp(50 + 50 * (buy - sell) / max(buy + sell, 1)), 2)
    return score, f"90日間の内部者取引{len(rows)}件（買い{buy:.0f}、売り{sell:.0f}ドル）"


def _float_score(value: object):
    if value is None or float(value) <= 0:
        return None, "流通株式数未取得"
    shares = float(value)
    score = 90 if shares <= 1e6 else 80 if shares <= 5e6 else 65 if shares <= 20e6 else 50 if shares <= 50e6 else 35 if shares <= 100e6 else 20
    return float(score), f"実流通株式数 {shares:,.0f}株"


def _risk_from_events(conn: sqlite3.Connection, stock_id: int, as_of: str, codes: tuple[str, ...], days: int):
    placeholders = ",".join("?" for _ in codes)
    count = conn.execute(
        f"""SELECT COUNT(*) FROM event_intelligence WHERE stock_id=?
              AND date(available_time) BETWEEN date(?,'-{days - 1} days') AND date(?)
              AND review_status<>'REVIEW_REQUIRED'
              AND event_code IN ({placeholders})""",
        (stock_id, as_of, as_of, *codes),
    ).fetchone()[0]
    return int(count)


def recalculate_stock_score(conn: sqlite3.Connection, stock_id: int, as_of: str) -> ScoreResult | None:
    master = conn.execute("SELECT ticker,float_shares FROM stock_master WHERE stock_id=?", (stock_id,)).fetchone()
    rows = conn.execute(
        """SELECT trade_date AS date,open,high,low,close,adjusted_close,volume
           FROM stock_daily WHERE stock_id=? AND trade_date<=? AND is_final=1
           ORDER BY trade_date""",
        (stock_id, as_of),
    ).fetchall()
    has_full_market_history = len(rows) >= 20
    frame = latest = trend = None
    if has_full_market_history:
        frame = calculate_market_features(pd.DataFrame([dict(row) for row in rows]))
        market = latest_feature_scores(frame)
        latest = frame.iloc[-1]
        prior = frame["volume"].iloc[:-5].tail(20).mean() if len(frame) > 5 else None
        trend = float(frame["volume"].tail(5).mean() / prior) if prior and not pd.isna(prior) else None
    else:
        snapshot = conn.execute(
            """SELECT volume_ratio,dollar_volume FROM market_snapshot
               WHERE stock_id=? AND quote_date<=?
               ORDER BY datetime(snapshot_time) DESC LIMIT 1""",
            (stock_id, as_of),
        ).fetchone()
        if snapshot is None:
            return None
        ratio = max(0.0, float(snapshot["volume_ratio"] or 0))
        dollar_volume = max(0.0, float(snapshot["dollar_volume"] or 0))
        market = {
            "volume_score": round(clamp(ratio * 30), 2),
            "technical_score": 0.0,
            "liquidity_risk": 10.0 if dollar_volume >= 5_000_000 else 35.0 if dollar_volume >= 1_000_000 else 65.0 if dollar_volume >= 250_000 else 90.0,
        }

    news, news_reason = _news(conn, stock_id, as_of)
    continuity, event_reason = _events(conn, stock_id, as_of)
    insider, insider_reason = _insider(conn, stock_id, as_of)
    float_value, float_reason = _float_score(master["float_shares"])
    financial = conn.execute(
        """SELECT * FROM financial_analysis WHERE stock_id=? AND as_of_date<=?
           ORDER BY as_of_date DESC,analysis_date DESC LIMIT 1""",
        (stock_id, as_of),
    ).fetchone()
    offering_count = _risk_from_events(conn, stock_id, as_of, ("ATM_OFFERING", "PUBLIC_OFFERING", "PRIVATE_PLACEMENT"), 180)
    delisting_count = _risk_from_events(conn, stock_id, as_of, ("DELISTING_NOTICE", "DELISTING_OR_TRANSFER"), 365)

    features = FeatureSet(
        news_score=news or 0, event_continuity_score=continuity or 0,
        volume_score=market["volume_score"], float_score=float_value or 0,
        insider_score=insider or 0, technical_score=market["technical_score"],
        fundamental_score=float(financial["fundamental_score"]) if financial else 0,
        dilution_risk=float(financial["dilution_risk"]) if financial else min(100, 50 + offering_count * 15),
        delisting_risk=min(100, 70 + delisting_count * 10) if delisting_count else 0,
        liquidity_risk=market["liquidity_risk"],
        cash_risk=float(financial["cash_risk"]) if financial else 0,
    )
    available = {"volume_score"}
    if has_full_market_history:
        available.add("technical_score")
    if news is not None: available.add("news_score")
    if continuity is not None: available.add("event_continuity_score")
    if insider is not None: available.add("insider_score")
    if float_value is not None: available.add("float_score")
    if financial: available.add("fundamental_score")
    risks = {"liquidity_risk"}
    if financial or offering_count: risks.add("dilution_risk")
    if delisting_count: risks.add("delisting_risk")
    if financial: risks.add("cash_risk")
    alpha, risk, net, rating, alpha_coverage, risk_coverage = calculate_available_scores(features, available, risks)

    reasons = {
        "NEWS": news_reason, "EVENT_CONTINUITY": event_reason,
        "VOLUME": f"20日出来高倍率に基づく評価 {features.volume_score:.1f}",
        "FLOAT": float_reason, "INSIDER": insider_reason,
        "TECHNICAL": f"1/5/20日騰落率・移動平均・20日高値更新 {features.technical_score:.1f}",
        "FUNDAMENTAL": "最新のSEC Companyfacts財務分析" if financial else "財務分析未取得",
        "SOCIAL": "データソース未接続", "OPTION": "データソース未接続",
        "DILUTION_RISK": "財務分析・180日間の増資イベント",
        "DELISTING_RISK": "365日間の上場廃止警告",
        "LIQUIDITY_RISK": "20日平均売買代金",
        "CASH_RISK": "最新のSEC Companyfacts財務分析" if financial else "財務分析未取得",
    }
    feature_names = list(WEIGHTS)
    risk_names = list(RISK_WEIGHTS)
    labels = {name: name.removesuffix("_score").upper() for name in feature_names}
    labels.update({name: name.upper() for name in risk_names})
    components = []
    for name in feature_names:
        is_available = name in available
        raw = getattr(features, name) if is_available else None
        components.append((labels[name], raw, raw / 100 if raw is not None else None, WEIGHTS[name], raw * WEIGHTS[name] if raw is not None else 0, reasons[labels[name]]))
    for name in risk_names:
        is_available = name in risks
        raw = getattr(features, name) if is_available else None
        components.append((labels[name], raw, raw / 100 if raw is not None else None, -RISK_WEIGHTS[name] * 0.45, raw * -RISK_WEIGHTS[name] * 0.45 if raw is not None else 0, reasons[labels[name]]))
    components.append(("DATA_COVERAGE", alpha_coverage, alpha_coverage / 100, 0, 0, f"Alpha {alpha_coverage:.1f}% / Risk {risk_coverage:.1f}%"))

    explanation = f"統合スコアV3: Alpha={alpha:.1f}（網羅率{alpha_coverage:.1f}%）、Risk={risk:.1f}（網羅率{risk_coverage:.1f}%）。"
    conn.execute(
        """INSERT INTO score_daily(stock_id,score_date,news_score,event_continuity_score,volume_score,float_score,insider_score,technical_score,fundamental_score,social_score,option_score,alpha_score,risk_score,net_score,rating,explanation,model_version)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(stock_id,score_date) DO UPDATE SET news_score=excluded.news_score,event_continuity_score=excluded.event_continuity_score,volume_score=excluded.volume_score,float_score=excluded.float_score,insider_score=excluded.insider_score,technical_score=excluded.technical_score,fundamental_score=excluded.fundamental_score,social_score=excluded.social_score,option_score=excluded.option_score,alpha_score=excluded.alpha_score,risk_score=excluded.risk_score,net_score=excluded.net_score,rating=excluded.rating,explanation=excluded.explanation,model_version=excluded.model_version""",
        (stock_id, as_of, features.news_score, features.event_continuity_score, features.volume_score, features.float_score, features.insider_score, features.technical_score, features.fundamental_score, features.social_score, features.option_score, alpha, risk, net, rating, explanation, MODEL_VERSION),
    )
    conn.execute("DELETE FROM score_component WHERE stock_id=? AND score_date=?", (stock_id, as_of))
    conn.executemany(
        """INSERT INTO score_component(stock_id,score_date,model_version,component_name,raw_value,normalized_value,weight,points,explanation) VALUES(?,?,?,?,?,?,?,?,?)""",
        [(stock_id, as_of, MODEL_VERSION, *component) for component in components],
    )
    if latest is not None:
        conn.execute(
            """INSERT INTO stock_feature_daily(stock_id,trade_date,return_1d,return_5d,return_20d,volume_ratio_20d,volume_trend_5d,breakout_20d,news_count_7d,positive_event_count_30d,insider_buy_value_90d,offering_risk_180d,reverse_split_365d)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(stock_id,trade_date) DO UPDATE SET return_1d=excluded.return_1d,return_5d=excluded.return_5d,return_20d=excluded.return_20d,volume_ratio_20d=excluded.volume_ratio_20d,volume_trend_5d=excluded.volume_trend_5d,breakout_20d=excluded.breakout_20d,news_count_7d=excluded.news_count_7d,positive_event_count_30d=excluded.positive_event_count_30d,insider_buy_value_90d=excluded.insider_buy_value_90d,offering_risk_180d=excluded.offering_risk_180d,reverse_split_365d=excluded.reverse_split_365d""",
            (stock_id, str(latest["date"]), float(latest["return_1d"]), float(latest["return_5d"]), float(latest["return_20d"]), float(latest["volume_ratio_20d"]), trend, int(latest["breakout_20d"]), 0 if news is None else conn.execute("SELECT COUNT(*) FROM news_item WHERE stock_id=? AND date(published_at) BETWEEN date(?,'-6 days') AND date(?)", (stock_id, as_of, as_of)).fetchone()[0], 0 if continuity is None else conn.execute("SELECT COUNT(*) FROM event_intelligence WHERE stock_id=? AND date(available_time) BETWEEN date(?,'-29 days') AND date(?) AND signed_score>0 AND review_status<>'REVIEW_REQUIRED'", (stock_id, as_of, as_of)).fetchone()[0], 0, int(offering_count > 0), int(_risk_from_events(conn, stock_id, as_of, ("REVERSE_SPLIT",), 365) > 0)),
        )
    return ScoreResult(stock_id, as_of, alpha, risk, net, rating, alpha_coverage, risk_coverage)
