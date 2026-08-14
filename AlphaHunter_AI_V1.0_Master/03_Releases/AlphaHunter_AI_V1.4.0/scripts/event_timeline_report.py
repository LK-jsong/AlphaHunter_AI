from __future__ import annotations
import argparse, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection
from app.event_engine.explainer import explain_stock

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    p.add_argument("--days", type=int, default=90)
    a = p.parse_args()
    with get_connection() as conn:
        rows = conn.execute("""SELECT ei.event_code,ei.signed_score,ei.confidence,
            ei.materiality_score,ei.severity,ei.available_time,ei.explanation
            FROM event_intelligence ei
            JOIN stock_master sm ON sm.stock_id=ei.stock_id
            WHERE sm.ticker=? AND ei.available_time >= datetime('now', ?)
            ORDER BY ei.available_time""", (a.ticker.upper(), f"-{a.days} days")).fetchall()
    data = [dict(r) for r in rows]
    print(explain_stock(a.ticker.upper(), data))
    for r in data:
        print(f"{r['available_time']} | {r['event_code']:<24} | {r['signed_score']:>7.2f} | {r['severity']}")

if __name__ == "__main__":
    main()
