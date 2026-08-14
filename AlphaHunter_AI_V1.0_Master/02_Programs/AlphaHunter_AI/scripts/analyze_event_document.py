from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.event_engine import build_event_classifier, score_event

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--source-type", default="SEC")
    p.add_argument("--form-type")
    p.add_argument("--published-at", required=True)
    p.add_argument("--available-time", required=True)
    p.add_argument("--title", default="")
    p.add_argument("--source-url", default="")
    p.add_argument("--accession-no", default="")
    a = p.parse_args()

    text = Path(a.file).read_text(encoding="utf-8", errors="ignore")
    classifier = build_event_classifier()

    with get_connection() as conn:
        stock = conn.execute("SELECT stock_id FROM stock_master WHERE ticker=?", (a.ticker.upper(),)).fetchone()
        if not stock:
            raise SystemExit(f"Ticker not found: {a.ticker}")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        cur = conn.execute("""INSERT INTO event_raw_document(
            stock_id,source_type,form_type,accession_no,published_at,available_time,
            source_url,title,raw_text,content_hash
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(source_type,accession_no) DO UPDATE SET raw_text=excluded.raw_text
        RETURNING document_id""", (
            stock["stock_id"], a.source_type, a.form_type, a.accession_no or digest,
            a.published_at, a.available_time, a.source_url, a.title, text, digest
        ))
        document_id = cur.fetchone()[0]
        candidates = classifier.classify(
            text, a.source_type, a.form_type,
            conn=conn, document_id=document_id,
        )

        for c in candidates:
            repeat = conn.execute("""SELECT COUNT(*) FROM event_intelligence
                WHERE stock_id=? AND event_code=? AND available_time >= datetime(?, '-30 days')
                  AND available_time < ?""",
                (stock["stock_id"], c.event_code, a.available_time, a.available_time)
            ).fetchone()[0]
            d = score_event(c, repeat, source_reliability=1.0 if a.source_type=="SEC" else 0.85)
            conn.execute("""INSERT INTO event_intelligence(
                stock_id,document_id,event_code,category_code,polarity,signed_score,
                confidence,materiality_score,severity,repeat_count_30d,event_time,
                available_time,title,summary,evidence_json,explanation,
                model_version,classification_method,review_status,ai_request_id
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(stock_id,document_id,event_code) DO UPDATE SET
                signed_score=excluded.signed_score,confidence=excluded.confidence,
                materiality_score=excluded.materiality_score,severity=excluded.severity,
                repeat_count_30d=excluded.repeat_count_30d,
                evidence_json=excluded.evidence_json,
                explanation=excluded.explanation,
                model_version=excluded.model_version,
                classification_method=excluded.classification_method,
                review_status=excluded.review_status,
                ai_request_id=excluded.ai_request_id
            """, (
                stock["stock_id"], document_id, c.event_code, c.category_code, c.polarity,
                d.signed_score, d.confidence, d.materiality_score, d.severity, repeat,
                a.published_at, a.available_time, c.title, c.summary,
                json.dumps(c.evidence or [], ensure_ascii=False), d.explanation,
                c.model_version,c.classification_method,
                "REVIEW_REQUIRED" if c.requires_review else "AUTO_ACCEPTED",
                c.ai_request_id,
            ))
            print(json.dumps({**c.to_dict(), **d.__dict__, "repeat_count_30d": repeat}, ensure_ascii=False))
    if not candidates:
        print("No material event detected.")

if __name__ == "__main__":
    main()
