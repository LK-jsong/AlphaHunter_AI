from __future__ import annotations

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings
from app.db import get_connection
from app.schema_migrations import apply_schema_migrations


def main() -> None:
    with get_connection() as conn:
        apply_schema_migrations(conn)
        usage = conn.execute(
            """SELECT COUNT(*) requests,
                      COALESCE(SUM(CASE WHEN status='SUCCESS' THEN 1 ELSE 0 END),0) successes,
                      COALESCE(SUM(CASE WHEN status='FAILED' THEN 1 ELSE 0 END),0) failures,
                      COALESCE(SUM(CASE WHEN status='SKIPPED' THEN 1 ELSE 0 END),0) skipped,
                      COALESCE(SUM(input_tokens),0) input_tokens,
                      COALESCE(SUM(output_tokens),0) output_tokens,
                      COALESCE(SUM(estimated_cost_usd),0) cost
               FROM ai_usage_log
               WHERE strftime('%Y-%m',started_at)=strftime('%Y-%m','now')"""
        ).fetchone()
        events = conn.execute(
            """SELECT COUNT(*) total,
                      COALESCE(SUM(classification_method='AI'),0) ai,
                      COALESCE(SUM(review_status='REVIEW_REQUIRED'),0) review
               FROM event_intelligence"""
        ).fetchone()
    print(json.dumps({
        "configured": bool(
            settings.ai_classification_enabled
            and os.getenv("OPENAI_API_KEY", "").strip()
        ),
        "model": settings.ai_classification_model,
        "monthly_budget_usd": settings.max_ai_monthly_usd,
        "monthly_usage": {
            "requests": usage["requests"],
            "successes": usage["successes"],
            "failures": usage["failures"],
            "skipped": usage["skipped"],
            "input_tokens": usage["input_tokens"],
            "output_tokens": usage["output_tokens"],
            "estimated_cost_usd": round(float(usage["cost"]), 6),
            "remaining_budget_usd": round(max(0, settings.max_ai_monthly_usd - float(usage["cost"])), 6),
        },
        "classifications": {
            "total": events["total"],
            "ai": events["ai"],
            "review_required": events["review"],
        },
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
