from __future__ import annotations
import json
import re
from pathlib import Path
from app.event_engine.models import EventCandidate
from app.event_engine.taxonomy import EventTaxonomy

class RuleEventClassifier:
    def __init__(self, taxonomy: EventTaxonomy, rules_path: Path):
        self.taxonomy = taxonomy
        self.rules = json.loads(rules_path.read_text(encoding="utf-8"))["rules"]

    def classify(
        self,
        text: str,
        source_type: str,
        form_type: str | None = None,
        *,
        enforce_form_type: bool = True,
        **_: object,
    ) -> list[EventCandidate]:
        normalized = re.sub(r"\s+", " ", text.lower())
        candidates = []
        for rule in self.rules:
            keywords = [k.lower() for k in rule["keywords"]]
            matched = [k for k in keywords if k in normalized]
            if not matched:
                continue
            allowed_forms = rule.get("form_types", [])
            form_match = not allowed_forms or (form_type in allowed_forms)
            if enforce_form_type and allowed_forms and not form_match:
                continue
            meta = self.taxonomy.get(rule["event_code"])
            confidence = min(0.99, 0.55 + rule.get("confidence_boost", 0) + 0.06 * len(matched))
            materiality = min(100.0, meta["base_score"] * 0.72 + rule.get("materiality_boost", 0))
            evidence = []
            lower_text = text.lower()
            for keyword in matched[:5]:
                start = lower_text.find(keyword)
                if start < 0:
                    continue
                left = max(0, start - 90)
                right = min(len(text), start + len(keyword) + 150)
                evidence.append(text[left:right].strip())
            candidates.append(EventCandidate(
                event_code=rule["event_code"],
                category_code=meta["category_code"],
                title=meta["name"],
                summary=f"Matched {len(matched)} rule keyword(s).",
                polarity=int(meta["polarity"]),
                base_score=float(meta["base_score"]),
                confidence=round(confidence, 3),
                materiality_score=round(materiality, 2),
                source_type=source_type,
                form_type=form_type,
                evidence=evidence[:5],
            ))
        return sorted(candidates, key=lambda x: (x.confidence, x.materiality_score), reverse=True)
