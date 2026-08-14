from pathlib import Path
import sys
from datetime import date

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection
from app.scoring import FeatureSet, calculate_scores


STOCKS = [
    ("VEEE", "Twin Vee PowerCats Co.", "NASDAQ", "COMMON", "Consumer Cyclical"),
    ("MRAI", "Marpai, Inc.", "NASDAQ", "COMMON", "Healthcare"),
    ("NXTC", "NextCure, Inc.", "NASDAQ", "COMMON", "Healthcare"),
    ("ITHR", "Ithera Medical / Research Case", "NASDAQ", "COMMON", "Research"),
    ("SNHO", "SNHO Research Case", "NASDAQ", "COMMON", "Research"),
    ("PSNYW", "Polestar Automotive Holding UK PLC Warrant", "NASDAQ", "WARRANT", "Automotive"),
]

DEMO_FEATURES = {
    "VEEE": FeatureSet(news_score=92, event_continuity_score=35, volume_score=96, float_score=90,
                       insider_score=55, technical_score=85, fundamental_score=35,
                       social_score=62, option_score=20, dilution_risk=62,
                       delisting_risk=38, liquidity_risk=65, cash_risk=60),
    "MRAI": FeatureSet(news_score=82, event_continuity_score=88, volume_score=75, float_score=86,
                       insider_score=45, technical_score=72, fundamental_score=78,
                       social_score=50, option_score=15, dilution_risk=55,
                       delisting_risk=45, liquidity_risk=55, cash_risk=58),
    "NXTC": FeatureSet(news_score=70, event_continuity_score=75, volume_score=65, float_score=70,
                       insider_score=40, technical_score=66, fundamental_score=68,
                       social_score=30, option_score=20, dilution_risk=52,
                       delisting_risk=25, liquidity_risk=45, cash_risk=48),
    "ITHR": FeatureSet(news_score=60, event_continuity_score=62, volume_score=72, float_score=80,
                       insider_score=25, technical_score=68, fundamental_score=48,
                       social_score=35, option_score=10, dilution_risk=65,
                       delisting_risk=50, liquidity_risk=68, cash_risk=62),
    "SNHO": FeatureSet(news_score=45, event_continuity_score=30, volume_score=94, float_score=95,
                       insider_score=15, technical_score=78, fundamental_score=25,
                       social_score=70, option_score=5, dilution_risk=72,
                       delisting_risk=65, liquidity_risk=82, cash_risk=75),
    "PSNYW": FeatureSet(news_score=55, event_continuity_score=55, volume_score=70, float_score=40,
                        insider_score=20, technical_score=65, fundamental_score=35,
                        social_score=42, option_score=0, dilution_risk=70,
                        delisting_risk=35, liquidity_risk=60, cash_risk=68),
}


def main() -> None:
    today = date.today().isoformat()
    with get_connection() as conn:
        for ticker, name, exchange, security_type, sector in STOCKS:
            conn.execute(
                """
                INSERT INTO stock_master
                    (ticker, company_name, exchange, security_type, sector)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ticker) DO UPDATE SET
                    company_name=excluded.company_name,
                    exchange=excluded.exchange,
                    security_type=excluded.security_type,
                    sector=excluded.sector,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (ticker, name, exchange, security_type, sector),
            )

        rows = conn.execute(
            "SELECT stock_id, ticker FROM stock_master WHERE ticker IN (?, ?, ?, ?, ?, ?)",
            tuple(DEMO_FEATURES.keys()),
        ).fetchall()

        for row in rows:
            ticker = row["ticker"]
            f = DEMO_FEATURES[ticker]
            alpha, risk, net, rating = calculate_scores(f)
            explanation = (
                f"Demo only: alpha={alpha}, risk={risk}, net={net}. "
                "Replace with verified market and event data."
            )
            conn.execute(
                """
                INSERT INTO score_daily (
                    stock_id, score_date, news_score, event_continuity_score,
                    volume_score, float_score, insider_score, technical_score,
                    fundamental_score, social_score, option_score,
                    alpha_score, risk_score, net_score, rating, explanation
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(stock_id, score_date) DO UPDATE SET
                    alpha_score=excluded.alpha_score,
                    risk_score=excluded.risk_score,
                    net_score=excluded.net_score,
                    rating=excluded.rating,
                    explanation=excluded.explanation
                """,
                (
                    row["stock_id"], today,
                    f.news_score, f.event_continuity_score,
                    f.volume_score, f.float_score, f.insider_score,
                    f.technical_score, f.fundamental_score,
                    f.social_score, f.option_score,
                    alpha, risk, net, rating, explanation,
                ),
            )
    print("Demo stocks and scores inserted.")


if __name__ == "__main__":
    main()
