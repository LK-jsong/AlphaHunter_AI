from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
import sqlite3

import requests

from app.config import Settings, settings
from app.db import get_connection
from app.event_engine.models import EventCandidate
from app.event_engine.rule_classifier import RuleEventClassifier
from app.event_engine.taxonomy import EventTaxonomy
from app.schema_migrations import apply_schema_migrations


RESPONSES_URL = "https://api.openai.com/v1/responses"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _output_text(payload: dict) -> str:
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    for item in payload.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                return str(content.get("text") or "")
            if content.get("type") == "refusal":
                raise ValueError(f"AI classification refused: {content.get('refusal', '')}")
    raise ValueError("AI response did not contain output_text")


def _document_excerpt(text: str, rules: list[EventCandidate], limit: int) -> str:
    if len(text) <= limit:
        return text
    windows = []
    lower = text.lower()
    for candidate in rules:
        for evidence in candidate.evidence or []:
            needle = evidence[:80].lower()
            position = lower.find(needle)
            if position >= 0:
                windows.append(text[max(0, position - 500):position + 1500])
    joined = "\n\n---\n\n".join(windows)
    if joined:
        return joined[:limit]
    first = int(limit * 0.7)
    return text[:first] + "\n\n--- DOCUMENT END ---\n\n" + text[-(limit - first):]


class HybridEventClassifier:
    """Rule-first classifier with budgeted structured AI enrichment."""

    def __init__(
        self,
        taxonomy: EventTaxonomy,
        rule_classifier: RuleEventClassifier,
        config: Settings = settings,
        *,
        session: requests.Session | None = None,
    ):
        self.taxonomy = taxonomy
        self.rule_classifier = rule_classifier
        self.config = config
        self.session = session or requests.Session()
        self.calls = 0

    @property
    def configured(self) -> bool:
        return bool(
            self.config.ai_classification_enabled
            and os.getenv("OPENAI_API_KEY", "").strip()
        )

    def _schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "events": {
                    "type": "array",
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "properties": {
                            "event_code": {
                                "type": "string",
                                "enum": sorted(self.taxonomy.events),
                            },
                            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                            "materiality_score": {"type": "number", "minimum": 0, "maximum": 100},
                            "summary": {"type": "string", "maxLength": 300},
                            "evidence_quote": {"type": "string", "maxLength": 400},
                        },
                        "required": [
                            "event_code", "confidence", "materiality_score",
                            "summary", "evidence_quote",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["events"],
            "additionalProperties": False,
        }

    def _monthly_spend(self, conn: sqlite3.Connection) -> float:
        row = conn.execute(
            """SELECT COALESCE(SUM(estimated_cost_usd),0) FROM ai_usage_log
               WHERE status='SUCCESS'
                 AND strftime('%Y-%m',started_at)=strftime('%Y-%m','now')"""
        ).fetchone()
        return float(row[0] or 0)

    def _candidates(self, result: dict, text: str, request_id: int) -> list[EventCandidate]:
        candidates = []
        for raw in result.get("events", []):
            code = str(raw.get("event_code") or "")
            quote = str(raw.get("evidence_quote") or "").strip()
            confidence = float(raw.get("confidence") or 0)
            if code not in self.taxonomy.events or not quote or quote not in text:
                continue
            if confidence < 0.45:
                continue
            meta = self.taxonomy.get(code)
            candidates.append(EventCandidate(
                event_code=code,
                category_code=meta["category_code"],
                title=meta["name"],
                summary=str(raw.get("summary") or "")[:300],
                polarity=int(meta["polarity"]),
                base_score=float(meta["base_score"]),
                confidence=round(confidence, 3),
                materiality_score=round(float(raw.get("materiality_score") or 0), 2),
                source_type="AI",
                evidence=[quote],
                classification_method="AI",
                model_version=f"openai:{self.config.ai_classification_model}",
                requires_review=confidence < self.config.ai_min_confidence,
                ai_request_id=request_id,
            ))
        return candidates

    def classify(
        self,
        text: str,
        source_type: str,
        form_type: str | None = None,
        *,
        enforce_form_type: bool = True,
        conn: sqlite3.Connection | None = None,
        document_id: int | None = None,
    ) -> list[EventCandidate]:
        rules = self.rule_classifier.classify(
            text, source_type, form_type,
            enforce_form_type=enforce_form_type,
        )
        if not self.configured or self.calls >= self.config.ai_max_calls_per_run:
            return rules

        excerpt = _document_excerpt(text, rules, self.config.ai_max_document_chars)
        request_key = hashlib.sha256(
            f"{self.config.ai_classification_model}|{source_type}|{form_type}|{excerpt}".encode("utf-8")
        ).hexdigest()
        context = nullcontext(conn) if conn is not None else get_connection()
        with context as db:
            apply_schema_migrations(db)
            cached = db.execute(
                """SELECT ai_request_id,response_json FROM ai_usage_log
                   WHERE request_key=? AND model=? AND status='SUCCESS'
                     AND response_json IS NOT NULL
                   ORDER BY ai_request_id DESC LIMIT 1""",
                (request_key, self.config.ai_classification_model),
            ).fetchone()
            if cached:
                ai = self._candidates(json.loads(cached["response_json"]), excerpt, cached["ai_request_id"])
                return self._merge(rules, ai)
            estimated_max = (
                len(excerpt) / 4 * self.config.ai_input_usd_per_mtok
                + 1200 * self.config.ai_output_usd_per_mtok
            ) / 1_000_000
            if self._monthly_spend(db) + estimated_max > self.config.max_ai_monthly_usd:
                db.execute(
                    """INSERT INTO ai_usage_log(
                        operation,model,document_id,request_key,status,
                        fallback_reason,finished_at
                    ) VALUES('EVENT_CLASSIFICATION',?,?,?,'SKIPPED','BUDGET_LIMIT',?)""",
                    (self.config.ai_classification_model, document_id, request_key, _now()),
                )
                self.calls = self.config.ai_max_calls_per_run
                return rules
            request_id = db.execute(
                """INSERT INTO ai_usage_log(operation,model,document_id,request_key)
                   VALUES('EVENT_CLASSIFICATION',?,?,?)""",
                (self.config.ai_classification_model, document_id, request_key),
            ).lastrowid
            db.commit()
            try:
                payload = {
                    "model": self.config.ai_classification_model,
                    "store": False,
                    "reasoning": {"effort": "none"},
                    "max_output_tokens": 1200,
                    "input": [
                        {
                            "role": "system",
                            "content": (
                                "Classify only material corporate events explicitly supported by the document. "
                                "Use only event_code values from the schema. evidence_quote must be a short, exact, "
                                "verbatim substring of DOCUMENT. Return no event when evidence is insufficient."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"SOURCE={source_type}; FORM={form_type or '-'}\n\nDOCUMENT:\n{excerpt}",
                        },
                    ],
                    "text": {
                        "format": {
                            "type": "json_schema",
                            "name": "event_classification",
                            "strict": True,
                            "schema": self._schema(),
                        }
                    },
                }
                response = self.session.post(
                    RESPONSES_URL,
                    headers={
                        "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=60,
                )
                response.raise_for_status()
                raw_response = response.json()
                parsed = json.loads(_output_text(raw_response))
                usage = raw_response.get("usage") or {}
                input_tokens = int(usage.get("input_tokens") or 0)
                output_tokens = int(usage.get("output_tokens") or 0)
                cost = (
                    input_tokens * self.config.ai_input_usd_per_mtok
                    + output_tokens * self.config.ai_output_usd_per_mtok
                ) / 1_000_000
                db.execute(
                    """UPDATE ai_usage_log SET status='SUCCESS',input_tokens=?,
                       output_tokens=?,estimated_cost_usd=?,response_json=?,finished_at=?
                       WHERE ai_request_id=?""",
                    (input_tokens, output_tokens, round(cost, 8), json.dumps(parsed, ensure_ascii=False), _now(), request_id),
                )
                self.calls += 1
                return self._merge(rules, self._candidates(parsed, excerpt, request_id))
            except Exception as exc:
                db.execute(
                    """UPDATE ai_usage_log SET status='FAILED',error_message=?,
                       fallback_reason='RULE_CLASSIFIER',finished_at=? WHERE ai_request_id=?""",
                    (str(exc)[:1000], _now(), request_id),
                )
                return rules

    @staticmethod
    def _merge(rules: list[EventCandidate], ai: list[EventCandidate]) -> list[EventCandidate]:
        merged = {candidate.event_code: candidate for candidate in rules}
        for candidate in ai:
            current = merged.get(candidate.event_code)
            if current is None or candidate.confidence >= current.confidence:
                merged[candidate.event_code] = candidate
        return sorted(merged.values(), key=lambda item: (item.requires_review, -item.confidence, -item.materiality_score))


def build_event_classifier(config: Settings = settings) -> HybridEventClassifier:
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    taxonomy = EventTaxonomy(root / "config/events/event_taxonomy.json")
    rules = RuleEventClassifier(taxonomy, root / "config/events/event_rules.json")
    return HybridEventClassifier(taxonomy, rules, config)
