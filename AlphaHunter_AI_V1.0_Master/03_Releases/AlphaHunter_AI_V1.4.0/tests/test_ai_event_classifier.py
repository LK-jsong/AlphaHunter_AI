from dataclasses import replace
import json
from pathlib import Path
import sqlite3

from app.config import settings
from app.event_engine.ai_classifier import HybridEventClassifier
from app.event_engine.rule_classifier import RuleEventClassifier
from app.event_engine.taxonomy import EventTaxonomy


ROOT = Path(__file__).resolve().parents[1]


class FakeResponse:
    def __init__(self, result: dict):
        self.result = result

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": json.dumps(self.result)}],
            }],
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        }


class FakeSession:
    def __init__(self, result: dict):
        self.result = result
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.result)


def connection():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript((ROOT / "app" / "schema.sql").read_text(encoding="utf-8"))
    return conn


def classifier(session, **overrides):
    taxonomy = EventTaxonomy(ROOT / "config/events/event_taxonomy.json")
    rules = RuleEventClassifier(taxonomy, ROOT / "config/events/event_rules.json")
    config = replace(
        settings,
        ai_classification_enabled=True,
        ai_classification_model="gpt-5.6-luna",
        ai_max_calls_per_run=50,
        ai_max_document_chars=12000,
        ai_min_confidence=0.65,
        ai_input_usd_per_mtok=1.0,
        ai_output_usd_per_mtok=6.0,
        max_ai_monthly_usd=20,
        **overrides,
    )
    return HybridEventClassifier(taxonomy, rules, config, session=session)


def test_ai_classification_requires_verbatim_evidence_and_tracks_cost(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    text = "The regulator granted final FDA approval for the product."
    session = FakeSession({"events": [{
        "event_code": "FDA_APPROVAL",
        "confidence": 0.92,
        "materiality_score": 95,
        "summary": "Regulatory approval was granted.",
        "evidence_quote": "granted final FDA approval",
    }]})
    conn = connection()

    found = classifier(session).classify(
        text, "NEWS", enforce_form_type=False, conn=conn
    )

    ai = next(item for item in found if item.event_code == "FDA_APPROVAL")
    assert ai.classification_method == "AI"
    assert ai.evidence == ["granted final FDA approval"]
    assert not ai.requires_review
    usage = conn.execute("SELECT * FROM ai_usage_log").fetchone()
    assert usage["status"] == "SUCCESS"
    assert usage["input_tokens"] == 1000
    assert usage["estimated_cost_usd"] == 0.0016


def test_invalid_ai_quote_is_discarded_and_cached_response_avoids_second_call(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    session = FakeSession({"events": [{
        "event_code": "FDA_APPROVAL", "confidence": 0.9,
        "materiality_score": 90, "summary": "Claimed approval.",
        "evidence_quote": "this quote is not in the document",
    }]})
    conn = connection()
    engine = classifier(session)

    first = engine.classify("No regulatory decision was announced.", "NEWS", conn=conn)
    second = engine.classify("No regulatory decision was announced.", "NEWS", conn=conn)

    assert not any(item.classification_method == "AI" for item in first + second)
    assert len(session.calls) == 1


def test_ai_candidate_below_operating_threshold_requires_review(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    text = "Acme selected the platform for an enterprise-wide deployment."
    session = FakeSession({"events": [{
        "event_code": "CUSTOMER_EXPANSION", "confidence": 0.55,
        "materiality_score": 65, "summary": "A customer expanded usage.",
        "evidence_quote": "enterprise-wide deployment",
    }]})

    found = classifier(session).classify(text, "NEWS", conn=connection())

    ai = next(item for item in found if item.classification_method == "AI")
    assert ai.requires_review


def test_budget_limit_skips_external_call_and_keeps_rule_result(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    conn = connection()
    conn.execute(
        """INSERT INTO ai_usage_log(
            operation,model,status,estimated_cost_usd,finished_at
        ) VALUES('EVENT_CLASSIFICATION','gpt-5.6-luna','SUCCESS',20,CURRENT_TIMESTAMP)"""
    )
    session = FakeSession({"events": []})

    found = classifier(session).classify(
        "The company announced an at-the-market sales agreement.",
        "SEC", "8-K", conn=conn,
    )

    assert any(item.event_code == "ATM_OFFERING" for item in found)
    assert session.calls == []
    assert conn.execute(
        "SELECT COUNT(*) FROM ai_usage_log WHERE status='SKIPPED' AND fallback_reason='BUDGET_LIMIT'"
    ).fetchone()[0] == 1
