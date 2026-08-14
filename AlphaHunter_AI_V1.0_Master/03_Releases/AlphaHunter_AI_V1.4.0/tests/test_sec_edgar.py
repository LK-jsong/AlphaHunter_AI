from pathlib import Path

from app.sec_edgar.form4_parser import parse_form4_xml
from app.sec_edgar.html_parser import parse_filing_html, split_8k_items
from app.sec_edgar.submissions import parse_recent_filings

ROOT = Path(__file__).resolve().parents[1]


def test_parse_recent_filings():
    sample = {
        "cik": "123456",
        "filings": {
            "recent": {
                "accessionNumber": ["0000000000-26-000001"],
                "filingDate": ["2026-07-17"],
                "reportDate": ["2026-07-17"],
                "acceptanceDateTime": ["20260717153000"],
                "form": ["8-K"],
                "primaryDocument": ["form8-k.htm"],
                "primaryDocDescription": ["CURRENT REPORT"],
                "items": ["1.01,9.01"],
                "fileNumber": ["001-00001"],
            }
        },
    }
    rows = parse_recent_filings(sample, {"8-K"})
    assert len(rows) == 1
    assert rows[0].available_time == "2026-07-17T15:30:00"


def test_parse_form4_purchase():
    content = (ROOT / "tests/fixtures/sample_form4.xml").read_bytes()
    txs = parse_form4_xml(content)
    assert len(txs) == 1
    assert txs[0].transaction_code == "P"
    assert txs[0].value == 2500.0
    assert txs[0].owner_role == "Chief Financial Officer"


def test_split_8k_items():
    html = b"""
    <html><head><title>8-K</title></head><body>
    <h2>Item 1.01 Entry into a Material Definitive Agreement</h2>
    <p>Major contract text.</p>
    <h2>Item 9.01 Financial Statements and Exhibits</h2>
    <p>Exhibit text.</p>
    </body></html>
    """
    parsed = parse_filing_html(html)
    sections = split_8k_items(parsed.plain_text)
    assert "1.01" in sections
    assert "9.01" in sections
