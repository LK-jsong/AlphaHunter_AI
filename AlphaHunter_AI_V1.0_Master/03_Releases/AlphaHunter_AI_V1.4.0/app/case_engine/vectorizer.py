from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from app.case_engine.models import FeatureVector


def _safe_log10(value: float | None) -> float | None:
    if value is None or value <= 0:
        return None
    return math.log10(value)


def build_feature_vector(conn, stock_id: int, ticker: str, as_of_date: str) -> FeatureVector:
    market = conn.execute(
        """SELECT * FROM stock_daily
           WHERE stock_id=? AND trade_date<=?
           ORDER BY trade_date DESC LIMIT 1""",
        (stock_id, as_of_date),
    ).fetchone()

    financial = conn.execute(
        """SELECT * FROM financial_analysis
           WHERE stock_id=? AND as_of_date<=?
           ORDER BY as_of_date DESC LIMIT 1""",
        (stock_id, as_of_date),
    ).fetchone()

    events = conn.execute(
        """SELECT event_code,signed_score,repeat_count_30d
           FROM event_intelligence
           WHERE stock_id=? AND date(available_time)<=date(?)
             AND date(available_time)>=date(?, '-30 days')""",
        (stock_id, as_of_date, as_of_date),
    ).fetchall()

    insider = conn.execute(
        """SELECT transaction_code,transaction_value
           FROM insider_trade
           WHERE stock_id=? AND transaction_date<=?
             AND transaction_date>=date(?, '-90 days')""",
        (stock_id, as_of_date, as_of_date),
    ).fetchall()

    positive_scores = [float(r["signed_score"]) for r in events if r["signed_score"] > 0]
    negative_scores = [abs(float(r["signed_score"])) for r in events if r["signed_score"] < 0]
    event_codes = Counter(r["event_code"] for r in events)
    continuity = max(event_codes.values()) if event_codes else 0

    insider_buy = sum(
        float(r["transaction_value"] or 0)
        for r in insider if (r["transaction_code"] or "").upper() == "P"
    )
    insider_sell = sum(
        float(r["transaction_value"] or 0)
        for r in insider if (r["transaction_code"] or "").upper() == "S"
    )

    values = {
        "market_return_5d": market["return_5d"] if market else None,
        "market_return_20d": market["return_20d"] if market else None,
        "volume_ratio_20d": market["volume_ratio_20d"] if market else None,
        "breakout_20d": market["breakout_20d"] if market else None,
        "dollar_volume_log": _safe_log10(market["dollar_volume"]) if market else None,

        "positive_event_score_30d": sum(positive_scores),
        "negative_event_score_30d": sum(negative_scores),
        "positive_event_count_30d": len(positive_scores),
        "negative_event_count_30d": len(negative_scores),
        "event_continuity_30d": continuity,
        "insider_buy_value_90d_log": _safe_log10(insider_buy),
        "insider_sell_value_90d_log": _safe_log10(insider_sell),

        "fundamental_score": financial["fundamental_score"] if financial else None,
        "financial_risk_score": financial["financial_risk_score"] if financial else None,
        "revenue_growth": financial["revenue_growth"] if financial else None,
        "gross_margin": financial["gross_margin"] if financial else None,
        "operating_cash_flow_margin": financial["operating_cash_flow_margin"] if financial else None,
        "shares_growth": financial["shares_growth"] if financial else None,
        "cash_risk": financial["cash_risk"] if financial else None,
        "dilution_risk": financial["dilution_risk"] if financial else None,
    }
    coverage = sum(v is not None for v in values.values()) / len(values)
    return FeatureVector(
        stock_id=stock_id, ticker=ticker, as_of_date=as_of_date,
        values=values, coverage=round(coverage, 4)
    )


def normalize_vector(values: dict[str, float | None], config: dict) -> dict[str, float | None]:
    spec_map = {x["code"]: x for x in config["features"]}
    result = {}
    for code, value in values.items():
        if value is None:
            result[code] = None
            continue
        spec = spec_map[code]
        scaled = float(value) / float(spec["scale"])
        clip = float(spec.get("clip", 1.0))
        result[code] = max(-clip, min(clip, scaled))
    return result
