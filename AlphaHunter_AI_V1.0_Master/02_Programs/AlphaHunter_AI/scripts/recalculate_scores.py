from datetime import date
from pathlib import Path
import sys, pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import get_connection
from app.market_features import latest_feature_scores
from app.scoring import FeatureSet, calculate_scores

def main():
    today = date.today().isoformat()
    with get_connection() as conn:
        stocks = conn.execute("SELECT stock_id,ticker FROM stock_master WHERE is_active=1").fetchall()
        for s in stocks:
            rows = conn.execute("""SELECT trade_date AS date,open,high,low,close,adjusted_close,volume,
              dollar_volume,volume_ratio_20d,return_1d,return_5d,return_20d,breakout_20d
              FROM stock_daily WHERE stock_id=? ORDER BY trade_date""", (s["stock_id"],)).fetchall()
            if len(rows) < 20:
                print(f"[SKIP] {s['ticker']}: fewer than 20 rows")
                continue
            m = latest_feature_scores(pd.DataFrame([dict(x) for x in rows]))
            f = FeatureSet(volume_score=m["volume_score"], technical_score=m["technical_score"],
                           liquidity_risk=m["liquidity_risk"])
            alpha, risk, net, rating = calculate_scores(f)
            explanation = f"Market V2: volume={f.volume_score:.1f}, technical={f.technical_score:.1f}, liquidity risk={f.liquidity_risk:.1f}."
            conn.execute("""INSERT INTO score_daily(stock_id,score_date,volume_score,technical_score,
              alpha_score,risk_score,net_score,rating,explanation,model_version)
              VALUES(?,?,?,?,?,?,?,?,?,'market-rule-v2')
              ON CONFLICT(stock_id,score_date) DO UPDATE SET
              volume_score=excluded.volume_score,technical_score=excluded.technical_score,
              alpha_score=excluded.alpha_score,risk_score=excluded.risk_score,
              net_score=excluded.net_score,rating=excluded.rating,
              explanation=excluded.explanation,model_version=excluded.model_version""",
              (s["stock_id"], today, f.volume_score, f.technical_score, alpha, risk, net, rating, explanation))
            print(f"[OK] {s['ticker']}: Net={net} {rating}")

if __name__ == "__main__":
    main()
