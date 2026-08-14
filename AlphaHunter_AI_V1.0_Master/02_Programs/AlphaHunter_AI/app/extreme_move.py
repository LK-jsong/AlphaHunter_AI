from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import json
import math
import sqlite3


MODEL_VERSION = "extreme-move-risk-v1"
EXTREME_MOVE_THRESHOLD_PCT = 50.0


@dataclass(frozen=True)
class ExtremeMoveAssessment:
    stock_id: int
    alert_date: str
    as_of_time: str
    predicted_for_date: str
    risk_score: float
    risk_level: str
    upside_score: float
    direction_label: str
    reference_price: float | None
    previous_close: float | None
    factors: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _next_weekday(value: str) -> str:
    result = date.fromisoformat(value) + timedelta(days=1)
    while result.weekday() >= 5:
        result += timedelta(days=1)
    return result.isoformat()


def _number(value: object, default: float = 0.0) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _price_rows(
    conn: sqlite3.Connection,
    stock_id: int,
    cutoff_date: str,
    limit: int = 22,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT trade_date, COALESCE(adjusted_close, close) AS price
        FROM stock_daily
        WHERE stock_id=? AND trade_date <= ? AND is_final=1
          AND COALESCE(adjusted_close, close) IS NOT NULL
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        (stock_id, cutoff_date, limit),
    ).fetchall()


def assess_extreme_move_risk(
    conn: sqlite3.Connection,
    stock_id: int,
    alert_date: str,
    *,
    as_of_time: str | None = None,
    snapshot: sqlite3.Row | None = None,
) -> ExtremeMoveAssessment:
    """Assess next-session extreme-move risk using only point-in-time data."""
    cutoff = as_of_time or f"{alert_date}T23:59:59+00:00"
    if snapshot is None:
        snapshot = conn.execute(
            """
            SELECT * FROM market_snapshot
            WHERE stock_id=? AND datetime(snapshot_time) <= datetime(?)
            ORDER BY datetime(snapshot_time) DESC
            LIMIT 1
            """,
            (stock_id, cutoff),
        ).fetchone()

    prices = _price_rows(conn, stock_id, alert_date)
    current_price = _number(snapshot["price"], 0.0) if snapshot else 0.0
    previous_close = (
        _number(snapshot["previous_close"], 0.0)
        if snapshot and snapshot["previous_close"] is not None
        else 0.0
    )
    volume_ratio = _number(snapshot["volume_ratio"], 0.0) if snapshot else 0.0
    if current_price <= 0 and prices:
        current_price = _number(prices[0]["price"])
    if previous_close <= 0:
        if snapshot and prices:
            previous_close = _number(prices[0]["price"])
        elif len(prices) > 1:
            previous_close = _number(prices[1]["price"])

    abs_change = (
        abs((current_price - previous_close) / previous_close * 100.0)
        if current_price > 0 and previous_close > 0
        else 0.0
    )
    chronological = list(reversed(prices))
    realized_changes = []
    for previous, current in zip(chronological, chronological[1:]):
        base = _number(previous["price"])
        if base > 0:
            realized_changes.append(
                abs((_number(current["price"]) - base) / base * 100.0)
            )
    recent_max_change = max(realized_changes, default=0.0)

    master = conn.execute(
        "SELECT market_cap_usd FROM stock_master WHERE stock_id=?",
        (stock_id,),
    ).fetchone()
    market_cap = _number(master["market_cap_usd"] if master else None)
    action_count = conn.execute(
        """
        SELECT (
            SELECT COUNT(*) FROM corporate_event
            WHERE stock_id=? AND datetime(available_time) <= datetime(?)
              AND datetime(available_time) >= datetime(?, '-30 days')
              AND event_type IN (
                  'REVERSE_SPLIT','SHARE_COMBINATION','ATM_OFFERING',
                  'PUBLIC_OFFERING','PRIVATE_PLACEMENT'
              )
        ) + (
            SELECT COUNT(*) FROM event_intelligence
            WHERE stock_id=? AND datetime(available_time) <= datetime(?)
              AND datetime(available_time) >= datetime(?, '-30 days')
              AND review_status<>'REVIEW_REQUIRED'
              AND event_code IN (
                  'REVERSE_SPLIT','ATM_OFFERING','PUBLIC_OFFERING',
                  'PRIVATE_PLACEMENT'
              )
        )
        """,
        (stock_id, cutoff, cutoff, stock_id, cutoff, cutoff),
    ).fetchone()[0]
    news = conn.execute(
        """
        SELECT COUNT(*) AS item_count, AVG(COALESCE(sentiment, 0)) AS sentiment
        FROM news_item
        WHERE stock_id=? AND datetime(published_at) <= datetime(?)
          AND datetime(published_at) >= datetime(?, '-7 days')
        """,
        (stock_id, cutoff, cutoff),
    ).fetchone()
    score = conn.execute(
        """
        SELECT alpha_score FROM score_daily
        WHERE stock_id=? AND score_date <= ?
        ORDER BY score_date DESC LIMIT 1
        """,
        (stock_id, alert_date),
    ).fetchone()

    risk = 15.0
    factors: list[str] = []
    if volume_ratio >= 1.5:
        points = min(28.0, volume_ratio * 7.0)
        risk += points
        factors.append(f"出来高倍率 {volume_ratio:.2f}倍")
    if abs_change >= 10:
        risk += min(24.0, abs_change * 0.4)
        factors.append(f"直近変動率 {abs_change:.1f}%")
    if recent_max_change >= 20:
        risk += min(16.0, recent_max_change * 0.25)
        factors.append(f"20営業日最大変動 {recent_max_change:.1f}%")
    if 0 < market_cap < 10_000_000:
        risk += 16.0
        factors.append("時価総額1,000万ドル未満")
    elif 0 < market_cap < 100_000_000:
        risk += 9.0
        factors.append("時価総額1億ドル未満")
    if action_count:
        risk += min(16.0, 8.0 + action_count * 3.0)
        factors.append("30日以内の株式併合・資金調達イベント")
    if news["item_count"]:
        risk += min(8.0, float(news["item_count"]) * 2.0)
        factors.append(f"7日以内の公開材料 {news['item_count']}件")
    risk = round(_clamp(risk), 2)
    risk_level = "HIGH" if risk >= 70 else "ELEVATED" if risk >= 50 else "NORMAL"

    upside = _number(score["alpha_score"] if score else None, 50.0)
    upside += _number(news["sentiment"] if news else None) * 15.0
    upside = round(_clamp(upside), 2)
    direction = "BULLISH" if upside >= 65 else "BEARISH" if upside <= 35 else "NEUTRAL"
    if not factors:
        factors.append("顕著な急変要因なし")
    return ExtremeMoveAssessment(
        stock_id=stock_id,
        alert_date=alert_date,
        as_of_time=cutoff,
        predicted_for_date=_next_weekday(alert_date),
        risk_score=risk,
        risk_level=risk_level,
        upside_score=upside,
        direction_label=direction,
        reference_price=current_price or None,
        previous_close=previous_close or None,
        factors=tuple(factors),
    )


def generate_extreme_move_alerts(
    conn: sqlite3.Connection,
    alert_date: str,
    *,
    as_of_time: str | None = None,
) -> tuple[ExtremeMoveAssessment, ...]:
    cutoff = as_of_time or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT stock_id FROM scan_target ORDER BY stock_id"
    ).fetchall()
    assessments = tuple(
        assess_extreme_move_risk(
            conn, row["stock_id"], alert_date, as_of_time=cutoff
        )
        for row in rows
    )
    conn.executemany(
        """
        INSERT INTO extreme_move_alert(
            stock_id, alert_date, as_of_time, predicted_for_date,
            risk_score, risk_level, upside_score, direction_label,
            reference_price, previous_close, factors_json, model_version
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(stock_id, alert_date) DO UPDATE SET
            as_of_time=excluded.as_of_time,
            predicted_for_date=excluded.predicted_for_date,
            risk_score=excluded.risk_score,
            risk_level=excluded.risk_level,
            upside_score=excluded.upside_score,
            direction_label=excluded.direction_label,
            reference_price=excluded.reference_price,
            previous_close=excluded.previous_close,
            factors_json=excluded.factors_json,
            model_version=excluded.model_version,
            created_at=CURRENT_TIMESTAMP
        """,
        [
            (
                item.stock_id, item.alert_date, item.as_of_time,
                item.predicted_for_date, item.risk_score, item.risk_level,
                item.upside_score, item.direction_label,
                item.reference_price, item.previous_close,
                json.dumps(item.factors, ensure_ascii=False), MODEL_VERSION,
            )
            for item in assessments
        ],
    )
    high_risk_signals = []
    for item in assessments:
        if item.risk_level != "HIGH":
            continue
        score_row = conn.execute(
            """
            SELECT MAX(score_date) FROM score_daily
            WHERE stock_id=? AND score_date<=?
            """,
            (item.stock_id, item.alert_date),
        ).fetchone()
        high_risk_signals.append(
            (
                item.stock_id, item.as_of_time, item.alert_date,
                score_row[0] if score_row else None,
                MODEL_VERSION, item.reference_price,
            )
        )
    conn.executemany(
        """
        INSERT INTO signal_history(
            stock_id, signal_time, trade_date, signal_type,
            score_date, model_version, entry_reference_price, status
        ) VALUES(?,?,?,'EXTREME_MOVE_RISK',?,?,?,'OPEN')
        ON CONFLICT(stock_id, trade_date, signal_type, model_version) DO UPDATE SET
            signal_time=excluded.signal_time,
            entry_reference_price=excluded.entry_reference_price
        """,
        high_risk_signals,
    )
    return assessments


def backtest_extreme_move_alerts(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
    *,
    alert_threshold: float = 70.0,
) -> dict:
    """Point-in-time backtest; future prices and future publications are excluded."""
    samples = []
    stock_ids = [
        row[0] for row in conn.execute(
            "SELECT DISTINCT stock_id FROM stock_daily WHERE is_final=1"
        )
    ]
    for stock_id in stock_ids:
        dates = [
            row[0] for row in conn.execute(
                """
                SELECT trade_date FROM stock_daily
                WHERE stock_id=? AND is_final=1
                  AND trade_date BETWEEN ? AND ?
                ORDER BY trade_date
                """,
                (stock_id, start_date, end_date),
            )
        ]
        for current_date in dates:
            current = conn.execute(
                """
                SELECT COALESCE(adjusted_close, close) FROM stock_daily
                WHERE stock_id=? AND trade_date=? AND is_final=1
                """,
                (stock_id, current_date),
            ).fetchone()[0]
            following = conn.execute(
                """
                SELECT trade_date, COALESCE(adjusted_close, close) AS price
                FROM stock_daily
                WHERE stock_id=? AND trade_date>? AND is_final=1
                ORDER BY trade_date LIMIT 1
                """,
                (stock_id, current_date),
            ).fetchone()
            if following is None or not current:
                continue
            assessment = assess_extreme_move_risk(
                conn,
                stock_id,
                current_date,
                as_of_time=f"{current_date}T23:59:59+00:00",
            )
            actual = abs((float(following["price"]) - float(current)) / float(current) * 100)
            samples.append((assessment.risk_score >= alert_threshold, actual >= EXTREME_MOVE_THRESHOLD_PCT))
    predicted = sum(item[0] for item in samples)
    actual = sum(item[1] for item in samples)
    true_positive = sum(item[0] and item[1] for item in samples)
    return {
        "samples": len(samples),
        "alerts": predicted,
        "actual_extreme_moves": actual,
        "true_positives": true_positive,
        "precision": true_positive / predicted if predicted else 0.0,
        "recall": true_positive / actual if actual else 0.0,
        "threshold_pct": EXTREME_MOVE_THRESHOLD_PCT,
        "model_version": MODEL_VERSION,
    }
