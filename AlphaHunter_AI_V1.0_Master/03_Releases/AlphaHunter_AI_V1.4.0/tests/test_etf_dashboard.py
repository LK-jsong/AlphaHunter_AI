from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_etf_tab_contains_market_rankings_and_requested_columns():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    assert 'data-view="etf"' in html
    assert 'data-etf-market="US"' in html
    assert 'data-etf-market="JP"' in html
    assert 'id="etf-refresh-button"' in html
    for column in ("排名", "商品", "类型", "レバレッジ", "価格", "长期历史收益（参考）", "风险", "推荐指数", "推荐理由"):
        assert column in html


def test_etf_ranking_defaults_to_recommendation_desc_and_supports_sorting():
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert 'sort: "recommendation"' in script
    assert 'direction: "desc"' in script
    assert "data-etf-sort" in (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "compareEtfValues" in script
    assert "renderEtfRanking" in script
    assert 'fetch("/api/etf-rankings"' in script
    assert 'fetch("/api/etf-rankings/refresh"' in script


def test_etf_products_link_to_moomoo_detail_pages():
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert "function moomooInstrumentUrl" in script
    assert "https://www.moomoo.com/ja/stock/" in script
    assert "{ market: row.market }" in script
    assert 'target="_blank"' in script
    assert 'rel="noopener noreferrer"' in script


def test_etf_ranking_displays_and_sorts_leverage():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert 'data-etf-sort="leverageSort"' in html
    assert "function formatEtfLeverage" in script
    assert 'row.leverage_type || "STANDARD"' in script
    assert 'class="etf-leverage' in script
