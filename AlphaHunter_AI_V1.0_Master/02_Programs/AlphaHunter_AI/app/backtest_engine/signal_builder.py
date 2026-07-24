from __future__ import annotations
import json
from app.case_engine import build_feature_vector, normalize_vector, compare_case
from app.backtest_engine.models import SignalCandidate
from app.backtest_engine.scoring import build_signal_strength, signal_rating


def _latest_score(conn, stock_id: int, signal_date: str):
    return conn.execute(
        """SELECT * FROM score_daily
           WHERE stock_id=? AND score_date<=?
           ORDER BY score_date DESC LIMIT 1""",
        (stock_id, signal_date),
    ).fetchone()


def _latest_market(conn, stock_id: int, signal_date: str):
    return conn.execute(
        """SELECT * FROM stock_daily
           WHERE stock_id=? AND trade_date<=?
           ORDER BY trade_date DESC LIMIT 1""",
        (stock_id, signal_date),
    ).fetchone()


def _max_similarity(conn, vector_normalized: dict, config: dict, stock_id: int, signal_date: str) -> float:
    cases = conn.execute(
        """SELECT cs.case_snapshot_id,cs.case_id,cs.case_name,
                  cs.anchor_date,cs.normalized_feature_json,sm.ticker
           FROM case_snapshot cs
           JOIN stock_master sm ON sm.stock_id=cs.stock_id
           WHERE cs.anchor_date < ?
             AND NOT (cs.stock_id=? AND cs.anchor_date=?)""",
        (signal_date, stock_id, signal_date),
    ).fetchall()
    best = 0.0
    for row in cases:
        result = compare_case(
            vector_normalized,
            json.loads(row["normalized_feature_json"]),
            config,
            {
                "case_id": row["case_id"],
                "case_name": row["case_name"],
                "ticker": row["ticker"],
                "anchor_date": row["anchor_date"],
            },
        )
        best = max(best, result.total_similarity)
    return round(best, 2)


def generate_candidates(conn, signal_date: str, feature_config: dict, backtest_config: dict) -> list[SignalCandidate]:
    rules = backtest_config["signal_rules"]
    stocks = conn.execute(
        "SELECT stock_id,ticker FROM stock_master WHERE is_active=1"
    ).fetchall()

    candidates = []
    for stock in stocks:
        market = _latest_market(conn, stock["stock_id"], signal_date)
        if not market:
            continue
        max_entry_price = rules.get("max_entry_price")
        if max_entry_price is not None and float(market["close"] or 0) > float(max_entry_price):
            continue
        if float(market["dollar_volume"] or 0) < rules["min_dollar_volume"]:
            continue

        score = _latest_score(conn, stock["stock_id"], signal_date)
        if not score:
            continue

        alpha = float(score["alpha_score"] or 0)
        risk = float(score["risk_score"] or 0)
        net = float(score["net_score"] or 0)
        if alpha < rules["min_alpha_score"] or risk > rules["max_risk_score"] or net < rules["min_net_score"]:
            continue

        vector = build_feature_vector(
            conn, stock["stock_id"], stock["ticker"], signal_date
        )
        if vector.coverage < rules["min_feature_coverage"]:
            continue
        normalized = normalize_vector(vector.values, feature_config)
        similarity = _max_similarity(
            conn, normalized, feature_config, stock["stock_id"], signal_date
        )
        if similarity < rules["min_similarity"]:
            continue

        strength = build_signal_strength(
            alpha, risk, net, similarity, vector.coverage
        )
        rating = signal_rating(strength, risk)
        reason = (
            f"Alpha={alpha:.1f}; Risk={risk:.1f}; Net={net:.1f}; "
            f"Similarity={similarity:.1f}; Coverage={vector.coverage:.0%}."
        )
        candidates.append(
            SignalCandidate(
                stock_id=stock["stock_id"],
                ticker=stock["ticker"],
                signal_date=signal_date,
                alpha_score=alpha,
                risk_score=risk,
                net_score=net,
                similarity_score=similarity,
                feature_coverage=vector.coverage,
                dollar_volume=float(market["dollar_volume"] or 0),
                signal_strength=strength,
                rating=rating,
                reason=reason,
            )
        )

    candidates.sort(key=lambda x: x.signal_strength, reverse=True)
    return candidates[: rules["max_daily_candidates"]]
