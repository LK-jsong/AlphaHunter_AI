from __future__ import annotations

from ast import literal_eval
from dataclasses import asdict, dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from typing import Callable

import pandas as pd

from app.config import settings
from app.event_engine import RuleEventClassifier, build_event_classifier, score_event
from app.market_data import MarketDataError, MoomooOpenDProvider, OperationCancelled
from app.news_providers import (
    AlpacaNewsProvider,
    FmpInformationProvider,
    NewsProviderError,
)
from app.scoring import FeatureSet, calculate_alpha, calculate_net_rating, clamp


ROOT = Path(__file__).resolve().parents[1]
NEWS_MODEL_VERSION = "information-fusion-v1"


@dataclass(frozen=True)
class NewsSyncResult:
    requested: int
    completed: int
    saved: int
    failed: int
    errors: tuple[str, ...] = ()
    sources: tuple[dict, ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def _candidate_rows(
    conn: sqlite3.Connection,
    as_of: str,
    limit: int,
) -> list[sqlite3.Row]:
    if limit < 1:
        return []
    return conn.execute(
        """
        WITH latest_score AS (
            SELECT stock_id, MAX(score_date) AS score_date
            FROM score_daily
            WHERE score_date <= ?
            GROUP BY stock_id
        )
        SELECT sm.stock_id, sm.ticker, COALESCE(sm.company_name, sm.ticker) company_name,
               sd.net_score, sd.alpha_score,
               COALESCE(ema.risk_score, 0) AS extreme_move_risk_score
        FROM scan_target st
        JOIN stock_master sm ON sm.stock_id=st.stock_id
        LEFT JOIN latest_score ls ON ls.stock_id=sm.stock_id
        LEFT JOIN score_daily sd
          ON sd.stock_id=ls.stock_id AND sd.score_date=ls.score_date
        LEFT JOIN extreme_move_alert ema
          ON ema.stock_id=sm.stock_id AND ema.alert_date=?
        WHERE sm.is_active=1
        ORDER BY COALESCE(ema.risk_score, 0) DESC,
                 COALESCE(sd.net_score, -1) DESC,
                 COALESCE(sd.alpha_score, -1) DESC,
                 sm.ticker
        LIMIT ?
        """,
        (as_of, as_of, int(limit)),
    ).fetchall()


def _related_values(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip().upper() for item in value if str(item).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw or raw == "[]":
            return []
        if raw.startswith("["):
            try:
                parsed = literal_eval(raw)
                return _related_values(parsed)
            except (SyntaxError, ValueError):
                pass
        return [item.strip().upper() for item in raw.split(",") if item.strip()]
    try:
        if pd.isna(value):
            return []
    except (TypeError, ValueError):
        pass
    return [str(value).strip().upper()]


def _security_ticker(value: str) -> str:
    parts = value.strip().upper().split(".")
    if len(parts) == 1:
        return parts[0]
    if parts[0] in {"US", "HK", "JP", "SG", "MY", "SH", "SZ"}:
        return parts[-1]
    if parts[-1] in {"US", "HK", "JP", "SG", "MY", "SH", "SZ"}:
        return parts[0]
    return parts[-1]


def _is_relevant(
    ticker: str,
    company_name: str,
    title: str,
    related: object,
) -> bool:
    ticker = ticker.upper()
    securities = _related_values(related)
    if securities:
        return any(_security_ticker(item) == ticker for item in securities)
    if re.search(rf"(?<![A-Z0-9]){re.escape(ticker)}(?![A-Z0-9])", title.upper()):
        return True
    company = company_name.strip()
    return len(company) >= 4 and company.lower() in title.lower()


def _published_at(value: object, as_of: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    cutoff = date.fromisoformat(as_of)
    if re.fullmatch(r"\d{1,2}/\d{1,2}", raw):
        month, day = (int(part) for part in raw.split("/"))
        parsed = datetime(cutoff.year, month, day, tzinfo=timezone.utc)
        if parsed.date() > cutoff:
            parsed = parsed.replace(year=cutoff.year - 1)
        return parsed
    try:
        parsed = pd.to_datetime(raw, errors="raise").to_pydatetime()
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _source_reliability(source: str, news_sub_type: str) -> float:
    normalized = f"{source} {news_sub_type}".lower()
    if any(token in normalized for token in (
        "sec", "nasdaq", "nyse", "notice", "press release", "company ir",
    )):
        return 1.0
    if any(token in normalized for token in ("reuters", "bloomberg", "dow jones", "mt newswires")):
        return 0.95
    if any(token in normalized for token in ("benzinga", "tipranks", "pr newswire")):
        return 0.85
    return 0.75


def _dedupe_hash(stock_id: int, title: str, source_url: str, published_at: str) -> str:
    identity = source_url.strip() or f"{title.strip()}|{published_at[:10]}"
    return hashlib.sha256(f"{stock_id}|{identity}".encode("utf-8")).hexdigest()


def _ingest_item(
    conn: sqlite3.Connection,
    classifier: RuleEventClassifier,
    stock: sqlite3.Row,
    item: pd.Series,
    as_of: str,
) -> bool:
    title = str(item.get("title") or "").strip()
    if not title or not _is_relevant(
        stock["ticker"], stock["company_name"], title, item.get("related_securities")
    ):
        return False
    published = _published_at(item.get("publish_time"), as_of)
    if published is None:
        return False
    as_of_end = datetime.combine(
        date.fromisoformat(as_of) + timedelta(days=1),
        datetime_time.min,
        tzinfo=timezone.utc,
    )
    if published >= as_of_end or published < as_of_end - timedelta(days=30):
        return False

    source = str(item.get("source") or "OpenD").strip()
    subtype = str(item.get("news_sub_type") or "NEWS").strip()
    provider_name = str(item.get("provider") or "OPEND").strip().upper()
    source_url = str(item.get("url") or "").strip()
    summary = str(item.get("summary") or "").strip()
    content = str(item.get("content") or "").strip()
    published_iso = published.isoformat(timespec="seconds")
    digest = _dedupe_hash(stock["stock_id"], title, source_url, published_iso)
    accession_no = f"{stock['stock_id']}:{digest}"

    document_text = "\n\n".join(
        part for part in (title, summary, content) if part
    )
    conn.execute(
        """
        INSERT INTO event_raw_document(
            stock_id, source_type, form_type, accession_no, published_at,
            available_time, source_url, title, raw_text, content_hash
        ) VALUES(?, 'NEWS', ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_type, accession_no) DO UPDATE SET
            source_url=excluded.source_url,
            title=excluded.title,
            raw_text=excluded.raw_text,
            content_hash=excluded.content_hash
        """,
        (
            stock["stock_id"], f"{provider_name}:{subtype}", accession_no,
            published_iso, published_iso, source_url or None, title,
            document_text, digest,
        ),
    )
    document_id = conn.execute(
        """
        SELECT document_id FROM event_raw_document
        WHERE source_type='NEWS' AND accession_no=?
        """,
        (accession_no,),
    ).fetchone()[0]

    candidates = classifier.classify(
        document_text,
        source_type=f"{provider_name}_NEWS",
        form_type=subtype,
        enforce_form_type=False,
        conn=conn,
        document_id=document_id,
    )
    strongest_sentiment = 0.0
    strongest_relevance = 0.0
    reliability = _source_reliability(source, subtype)
    for candidate in candidates:
        repeat = conn.execute(
            """
            SELECT COUNT(*) FROM event_intelligence
            WHERE stock_id=? AND event_code=?
              AND available_time >= datetime(?, '-30 days')
              AND available_time < ?
              AND (document_id IS NULL OR document_id<>?)
            """,
            (
                stock["stock_id"], candidate.event_code,
                published_iso, published_iso, document_id,
            ),
        ).fetchone()[0]
        decision = score_event(candidate, repeat, reliability)
        if abs(decision.signed_score) > abs(strongest_sentiment * 100):
            strongest_sentiment = decision.signed_score / 100
            strongest_relevance = decision.confidence
        conn.execute(
            """
            INSERT INTO event_intelligence(
                stock_id, document_id, event_code, category_code, polarity,
                signed_score, confidence, materiality_score, severity,
                repeat_count_30d, event_time, available_time, title, summary,
                evidence_json, explanation, model_version,
                classification_method,review_status,ai_request_id
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(stock_id, document_id, event_code) DO UPDATE SET
                signed_score=excluded.signed_score,
                confidence=excluded.confidence,
                materiality_score=excluded.materiality_score,
                severity=excluded.severity,
                repeat_count_30d=excluded.repeat_count_30d,
                evidence_json=excluded.evidence_json,
                explanation=excluded.explanation,
                model_version=excluded.model_version,
                classification_method=excluded.classification_method,
                review_status=excluded.review_status,
                ai_request_id=excluded.ai_request_id
            """,
            (
                stock["stock_id"], document_id, candidate.event_code,
                candidate.category_code, candidate.polarity,
                decision.signed_score, decision.confidence,
                decision.materiality_score, decision.severity, repeat,
                published_iso, published_iso, title, candidate.summary,
                json.dumps(candidate.evidence or [], ensure_ascii=False),
                decision.explanation, candidate.model_version,
                candidate.classification_method,
                "REVIEW_REQUIRED" if candidate.requires_review else "AUTO_ACCEPTED",
                candidate.ai_request_id,
            ),
        )

    conn.execute(
        """
        INSERT INTO news_item(
            stock_id, published_at, headline, summary, source_name,
            source_url, dedupe_hash, sentiment, relevance_score
        ) VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(dedupe_hash) DO UPDATE SET
            headline=excluded.headline,
            source_name=excluded.source_name,
            source_url=excluded.source_url,
            sentiment=excluded.sentiment,
            relevance_score=excluded.relevance_score
        """,
        (
            stock["stock_id"], published_iso, title, summary or None, source,
            source_url or None, digest, clamp(strongest_sentiment, -1, 1),
            clamp(strongest_relevance, 0, 1),
        ),
    )
    return True


def _news_score(conn: sqlite3.Connection, stock_id: int, as_of: str) -> tuple[float, str]:
    rows = conn.execute(
        """
        SELECT published_at, sentiment, relevance_score, source_name
        FROM news_item
        WHERE stock_id=?
          AND date(published_at) BETWEEN date(?, '-6 days') AND date(?)
        ORDER BY published_at DESC
        """,
        (stock_id, as_of, as_of),
    ).fetchall()
    signaled = [row for row in rows if float(row["relevance_score"] or 0) > 0]
    if not signaled:
        return 50.0, "直近7日間に対象銘柄と一致する重要ニュースがないため、中立値です。"
    cutoff = date.fromisoformat(as_of)
    weighted = 0.0
    total_weight = 0.0
    for row in signaled:
        published = _published_at(row["published_at"], as_of)
        if published is None:
            continue
        age = max(0, (cutoff - published.date()).days)
        freshness = 0.5 ** (age / 3.5)
        weight = freshness * float(row["relevance_score"] or 0)
        weighted += float(row["sentiment"] or 0) * weight
        total_weight += weight
    if total_weight <= 0:
        return 50.0, "ニュースの方向性を判定できなかったため、中立値です。"
    direction = weighted / total_weight
    coverage = min(1.0, math.log1p(len(signaled)) / math.log(6))
    value = clamp(50 + 50 * direction * coverage)
    sources = sorted({str(row["source_name"]) for row in signaled if row["source_name"]})
    source_text = "、".join(sources[:3])
    return round(value, 2), (
        f"直近7日間の重要ニュース{len(signaled)}件を、関連度と時間減衰で集約しました。"
        + (f" 情報源: {source_text}。" if source_text else "")
    )


def _continuity_score(
    conn: sqlite3.Connection,
    stock_id: int,
    as_of: str,
) -> tuple[float, str]:
    groups = conn.execute(
        """
        SELECT event_code,
               COUNT(DISTINCT date(available_time)) AS occurrence_days,
               AVG(signed_score) AS average_score
        FROM event_intelligence
        WHERE stock_id=?
          AND date(available_time) BETWEEN date(?, '-29 days') AND date(?)
          AND review_status<>'REVIEW_REQUIRED'
        GROUP BY event_code
        ORDER BY occurrence_days DESC, ABS(average_score) DESC
        """,
        (stock_id, as_of, as_of),
    ).fetchall()
    if not groups:
        return 50.0, "直近30日間に分類可能なイベントがないため、中立値です。"
    strongest = max(
        groups,
        key=lambda row: (
            int(row["occurrence_days"]), abs(float(row["average_score"] or 0))
        ),
    )
    days = int(strongest["occurrence_days"])
    average = float(strongest["average_score"] or 0)
    persistence = min(1.0, max(0, days - 1) / 3)
    magnitude = min(1.0, abs(average) / 100)
    direction = 1 if average > 0 else -1 if average < 0 else 0
    value = clamp(50 + 50 * direction * magnitude * (0.2 + 0.8 * persistence))
    return round(value, 2), (
        f"直近30日間の{strongest['event_code']}を{days}日で確認し、"
        "同一日の重複記事を除いて継続性を評価しました。"
    )


def _update_daily_score(
    conn: sqlite3.Connection,
    stock_id: int,
    as_of: str,
) -> None:
    # Use the unified Step 4 calculator whenever final market history exists.
    # The legacy path remains for newly discovered symbols without 20 bars.
    from app.score_engine import recalculate_stock_score

    if recalculate_stock_score(conn, stock_id, as_of) is not None:
        return
    row = conn.execute(
        "SELECT * FROM score_daily WHERE stock_id=? AND score_date=?",
        (stock_id, as_of),
    ).fetchone()
    if row is None:
        return
    news_value, news_reason = _news_score(conn, stock_id, as_of)
    continuity_value, continuity_reason = _continuity_score(conn, stock_id, as_of)
    features = FeatureSet(
        news_score=news_value,
        event_continuity_score=continuity_value,
        volume_score=float(row["volume_score"]),
        float_score=float(row["float_score"]),
        insider_score=float(row["insider_score"]),
        technical_score=float(row["technical_score"]),
        fundamental_score=float(row["fundamental_score"]),
        social_score=float(row["social_score"]),
        option_score=float(row["option_score"]),
    )
    alpha = calculate_alpha(features)
    risk = float(row["risk_score"])
    net, rating = calculate_net_rating(alpha, risk)
    explanation = (
        f"OpenD market + SEC/news fusion: news={news_value:.1f}, "
        f"continuity={continuity_value:.1f}, volume={features.volume_score:.1f}, "
        f"technical={features.technical_score:.1f}."
    )
    conn.execute(
        """
        UPDATE score_daily
        SET news_score=?, event_continuity_score=?, alpha_score=?, risk_score=?,
            net_score=?, rating=?, explanation=?, model_version=?
        WHERE stock_id=? AND score_date=?
        """,
        (
            news_value, continuity_value, alpha, risk, net, rating,
            explanation, NEWS_MODEL_VERSION, stock_id, as_of,
        ),
    )
    components = (
        ("NEWS", news_value, news_value / 100, 0.15, news_value * 0.15, news_reason),
        (
            "EVENT_CONTINUITY", continuity_value, continuity_value / 100,
            0.10, continuity_value * 0.10, continuity_reason,
        ),
    )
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
        [
            (stock_id, as_of, NEWS_MODEL_VERSION, *component)
            for component in components
        ],
    )


def _ingest_frame(
    conn: sqlite3.Connection,
    classifier: RuleEventClassifier,
    candidates: list[sqlite3.Row],
    frame: pd.DataFrame,
    as_of: str,
) -> int:
    saved = 0
    for stock in candidates:
        for _, item in frame.iterrows():
            saved += int(_ingest_item(conn, classifier, stock, item, as_of))
    return saved


def _save_earnings_calendar(
    conn: sqlite3.Connection,
    candidates: list[sqlite3.Row],
    events: list[dict],
    as_of: str,
) -> int:
    stock_by_ticker = {str(row["ticker"]).upper(): row for row in candidates}
    saved = 0
    for event in events:
        ticker = str(event.get("symbol") or "").upper()
        stock = stock_by_ticker.get(ticker)
        event_date = str(event.get("date") or "")[:10]
        if stock is None or not event_date:
            continue
        title = f"{ticker} earnings announcement"
        estimates = []
        if event.get("epsEstimated") is not None:
            estimates.append(f"estimated EPS={event['epsEstimated']}")
        if event.get("revenueEstimated") is not None:
            estimates.append(f"estimated revenue={event['revenueEstimated']}")
        before = conn.total_changes
        conn.execute(
            """
            INSERT INTO corporate_event(
                stock_id, event_time, available_time, event_type, title,
                summary, source_name, source_url, materiality_score, is_verified
            ) VALUES(?,?,?,?,?,?,?,?,50,0)
            ON CONFLICT(stock_id, event_time, event_type, title) DO UPDATE SET
                available_time=excluded.available_time,
                summary=excluded.summary,
                source_name=excluded.source_name,
                source_url=excluded.source_url
            """,
            (
                stock["stock_id"], f"{event_date}T00:00:00+00:00",
                f"{as_of}T00:00:00+00:00", "EARNINGS_SCHEDULED", title,
                "; ".join(estimates) or None, "FMP Earnings Calendar",
                "https://financialmodelingprep.com/stable/earnings-calendar",
            ),
        )
        saved += int(conn.total_changes > before)
    return saved


def information_source_status() -> tuple[dict, ...]:
    sec_ready = "@" in settings.sec_user_agent and "your-email" not in settings.sec_user_agent
    return (
        {
            "name": "OPEND_MARKET",
            "status": "CONFIGURED",
            "purpose": "market-data",
        },
        {
            "name": "SEC_EDGAR",
            "status": "CONFIGURED" if sec_ready else "NEEDS_CONFIGURATION",
            "purpose": "official-filings",
        },
        {
            "name": "ALPACA",
            "status": "CONFIGURED" if (
                settings.alpaca_api_key and settings.alpaca_api_secret
            ) else "NEEDS_CONFIGURATION",
            "purpose": "top-50-news",
        },
        {
            "name": "FMP",
            "status": "CONFIGURED" if settings.fmp_api_key else "NEEDS_CONFIGURATION",
            "purpose": "press-releases-and-calendar",
        },
        {
            "name": "OPENAI_EVENT_CLASSIFIER",
            "status": "CONFIGURED" if (
                settings.ai_classification_enabled
                and bool(os.getenv("OPENAI_API_KEY", "").strip())
            ) else "NEEDS_CONFIGURATION",
            "purpose": "structured-event-classification",
            "model": settings.ai_classification_model,
            "monthly_budget_usd": settings.max_ai_monthly_usd,
        },
    )


def sync_candidate_news(
    conn: sqlite3.Connection,
    as_of: str,
    *,
    limit: int | None = None,
    max_items: int | None = None,
    provider: object | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> NewsSyncResult:
    """Fetch top-candidate information using Alpaca, FMP, then OpenD fallback."""
    def check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise OperationCancelled("Scan cancelled by user.")

    def is_connection_failure(error: Exception) -> bool:
        message = str(error).lower()
        return any(token in message for token in (
            "connect timeout",
            "connection closed",
            "not listening",
            "remoteclose",
            "disconnect",
        ))

    check_cancelled()
    candidate_limit = settings.moomoo_news_candidate_limit if limit is None else limit
    item_limit = settings.moomoo_news_max_items if max_items is None else max_items
    candidates = _candidate_rows(conn, as_of, candidate_limit)
    if not candidates:
        return NewsSyncResult(0, 0, 0, 0)

    saved = 0
    errors: list[str] = []
    source_results: list[dict] = []
    classifier = build_event_classifier()

    if provider is not None:
        completed = 0
        for stock in candidates:
            check_cancelled()
            try:
                frame = provider.search_news(stock["ticker"], max_count=item_limit)
                for _, item in frame.iterrows():
                    saved += int(_ingest_item(conn, classifier, stock, item, as_of))
                _update_daily_score(conn, stock["stock_id"], as_of)
                completed += 1
            except (MarketDataError, OSError, ValueError, sqlite3.Error) as exc:
                errors.append(f"{stock['ticker']}: {exc}")
        return NewsSyncResult(
            requested=len(candidates), completed=completed, saved=saved,
            failed=len(candidates) - completed, errors=tuple(errors[:10]),
            sources=({"name": "INJECTED", "status": "SUCCESS", "items": saved},),
        )

    tickers = [str(row["ticker"]) for row in candidates]
    primary_success = False
    configured_order = set(settings.news_provider_order)

    alpaca = AlpacaNewsProvider(
        settings.alpaca_api_key,
        settings.alpaca_api_secret,
    )
    if "alpaca" not in configured_order:
        source_results.append({"name": "ALPACA", "status": "SKIPPED", "items": 0})
    elif not alpaca.enabled:
        source_results.append({"name": "ALPACA", "status": "DISABLED", "items": 0})
    else:
        try:
            check_cancelled()
            frame = alpaca.fetch_news(tickers, as_of)
            check_cancelled()
            item_count = _ingest_frame(conn, classifier, candidates, frame, as_of)
            saved += item_count
            primary_success = True
            source_results.append({
                "name": "ALPACA", "status": "SUCCESS", "items": item_count,
            })
        except (NewsProviderError, OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"ALPACA: {exc}")
            source_results.append({
                "name": "ALPACA", "status": "ERROR", "items": 0,
                "error": str(exc),
            })

    fmp = FmpInformationProvider(settings.fmp_api_key)
    if "fmp" not in configured_order:
        source_results.append({"name": "FMP", "status": "SKIPPED", "items": 0})
    elif not fmp.enabled:
        source_results.append({"name": "FMP", "status": "DISABLED", "items": 0})
    else:
        fmp_result = {"name": "FMP", "status": "ERROR", "items": 0, "events": 0}
        try:
            check_cancelled()
            frame = fmp.fetch_press_releases(tickers, as_of)
            check_cancelled()
            item_count = _ingest_frame(conn, classifier, candidates, frame, as_of)
            saved += item_count
            primary_success = True
            fmp_result.update(status="SUCCESS", items=item_count)
        except (NewsProviderError, OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"FMP press releases: {exc}")
            fmp_result["error"] = str(exc)
        try:
            check_cancelled()
            events = fmp.fetch_earnings_calendar(
                tickers,
                as_of,
                future_days=settings.fmp_earnings_future_days,
            )
            check_cancelled()
            event_count = _save_earnings_calendar(conn, candidates, events, as_of)
            fmp_result["events"] = event_count
            if fmp_result["status"] == "ERROR":
                fmp_result["status"] = "PARTIAL"
        except (NewsProviderError, OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"FMP earnings calendar: {exc}")
            fmp_result["calendar_error"] = str(exc)
        source_results.append(fmp_result)

    completed = len(candidates) if primary_success else 0
    if "opend" not in configured_order:
        source_results.append({"name": "OPEND_NEWS", "status": "SKIPPED", "items": 0})
    elif primary_success:
        source_results.append({"name": "OPEND_NEWS", "status": "FALLBACK_NOT_NEEDED", "items": 0})
    else:
        opend = MoomooOpenDProvider(
            host=settings.moomoo_host,
            port=settings.moomoo_port,
            market=settings.moomoo_market,
            request_interval_seconds=settings.moomoo_news_request_interval_seconds,
        )
        opend_completed = 0
        opend_saved = 0
        try:
            opend.__enter__()
            for stock in candidates:
                check_cancelled()
                try:
                    frame = opend.search_news(stock["ticker"], max_count=item_limit)
                    for _, item in frame.iterrows():
                        opend_saved += int(
                            _ingest_item(conn, classifier, stock, item, as_of)
                        )
                    opend_completed += 1
                except (MarketDataError, OSError, ValueError, sqlite3.Error) as exc:
                    errors.append(f"{stock['ticker']}: {exc}")
                    if is_connection_failure(exc):
                        break
        finally:
            opend.close()
        saved += opend_saved
        completed = opend_completed
        source_results.append({
            "name": "OPEND_NEWS",
            "status": "SUCCESS" if opend_completed else "ERROR",
            "items": opend_saved,
            "completed": opend_completed,
        })

    if completed:
        for stock in candidates:
            check_cancelled()
            _update_daily_score(conn, stock["stock_id"], as_of)

    return NewsSyncResult(
        requested=len(candidates),
        completed=completed,
        saved=saved,
        failed=len(candidates) - completed,
        errors=tuple(errors[:10]),
        sources=tuple(source_results),
    )
