from __future__ import annotations
import numpy as np
import pandas as pd

def calculate_market_features(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy().sort_values("date").reset_index(drop=True)
    if "adjusted_close" not in result.columns:
        result["adjusted_close"] = result["close"]
    result["dollar_volume"] = result["close"] * result["volume"]
    result["return_1d"] = result["close"].pct_change(1)
    result["return_5d"] = result["close"].pct_change(5)
    result["return_20d"] = result["close"].pct_change(20)
    prior_volume_mean = result["volume"].rolling(20, min_periods=5).mean().shift(1)
    result["volume_ratio_20d"] = result["volume"] / prior_volume_mean.replace(0, np.nan)
    prior_high = result["high"].rolling(20, min_periods=10).max().shift(1)
    result["breakout_20d"] = (result["close"] > prior_high).astype(int)
    result["sma_5"] = result["close"].rolling(5, min_periods=3).mean()
    result["sma_20"] = result["close"].rolling(20, min_periods=10).mean()
    result["trend_5_over_20"] = result["sma_5"] / result["sma_20"] - 1
    return result.replace([np.inf, -np.inf], np.nan)

def latest_feature_scores(df: pd.DataFrame) -> dict[str, float]:
    latest = df.iloc[-1]
    def val(name: str) -> float:
        x = latest.get(name, 0)
        return 0.0 if pd.isna(x) else float(x)
    volume_score = min(100.0, max(0.0, val("volume_ratio_20d") * 30.0))
    momentum = min(100.0, max(0.0, val("return_5d") * 250 + val("return_20d") * 100 + 30))
    technical = min(100.0, max(0.0, momentum * 0.55 + max(0.0, val("trend_5_over_20") * 500) + val("breakout_20d") * 25))
    avg_dv = float(df["dollar_volume"].tail(20).mean())
    liquidity_risk = 10 if avg_dv >= 5_000_000 else 35 if avg_dv >= 1_000_000 else 65 if avg_dv >= 250_000 else 90
    return {
        "volume_score": round(volume_score, 2),
        "technical_score": round(technical, 2),
        "liquidity_risk": float(liquidity_risk),
        "latest_dollar_volume": round(val("dollar_volume"), 2),
    }
