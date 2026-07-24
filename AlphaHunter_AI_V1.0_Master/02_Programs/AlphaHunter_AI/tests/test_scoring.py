from app.scoring import FeatureSet, calculate_scores


def test_high_risk_overrides_rating():
    features = FeatureSet(
        news_score=100,
        volume_score=100,
        technical_score=100,
        dilution_risk=100,
        delisting_risk=100,
        liquidity_risk=100,
        cash_risk=100,
    )
    alpha, risk, net, rating = calculate_scores(features)
    assert alpha > 0
    assert risk == 100
    assert rating == "HIGH_RISK"


def test_scores_are_bounded():
    alpha, risk, net, _ = calculate_scores(FeatureSet())
    assert 0 <= alpha <= 100
    assert 0 <= risk <= 100
    assert 0 <= net <= 100
