from app.backtest_engine.scoring import build_signal_strength, signal_rating
from app.backtest_engine.metrics import summarize_signals

def test_signal_strength_prefers_high_similarity():
    low=build_signal_strength(70,30,60,60,0.8)
    high=build_signal_strength(70,30,60,90,0.8)
    assert high>low

def test_high_risk_rejected():
    assert signal_rating(90,85)=="REJECT"

def test_summary_rates():
    rows=[
        {"return_5d":0.1,"return_20d":0.2,"return_30d":0.3,
         "max_gain_30d":0.6,"max_drawdown_30d":-0.1,
         "hit_20pct":1,"hit_50pct":1,"hit_100pct":0},
        {"return_5d":-0.1,"return_20d":0.0,"return_30d":0.1,
         "max_gain_30d":0.2,"max_drawdown_30d":-0.2,
         "hit_20pct":1,"hit_50pct":0,"hit_100pct":0},
    ]
    s=summarize_signals(rows)
    assert s["signal_count"]==2
    assert s["hit_50pct_rate"]==0.5
