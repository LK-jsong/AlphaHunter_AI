from pathlib import Path
from app.event_engine.taxonomy import EventTaxonomy
from app.event_engine.rule_classifier import RuleEventClassifier
from app.event_engine.scorer import score_event

ROOT = Path(__file__).resolve().parents[1]

def make_classifier():
    tax = EventTaxonomy(ROOT / "config/events/event_taxonomy.json")
    return RuleEventClassifier(tax, ROOT / "config/events/event_rules.json")

def test_detects_atm_offering():
    found = make_classifier().classify(
        "The company entered an at-the-market sales agreement under an ATM program.",
        "SEC", "8-K"
    )
    assert any(x.event_code == "ATM_OFFERING" for x in found)

def test_negative_event_has_negative_score():
    c = make_classifier().classify(
        "The company entered an at-the-market sales agreement under an ATM program.",
        "SEC", "8-K"
    )[0]
    d = score_event(c)
    assert d.signed_score < 0

def test_detects_major_contract():
    found = make_classifier().classify(
        "The registrant entered into a material definitive agreement and was awarded a contract.",
        "SEC", "8-K"
    )
    assert any(x.event_code == "MAJOR_CONTRACT" for x in found)


def test_detects_japanese_news_material_without_sec_form():
    found = make_classifier().classify(
        "対象企業が大型契約を獲得し、業績予想を上方修正",
        "MOOMOO_NEWS",
        enforce_form_type=False,
    )

    assert {item.event_code for item in found} >= {
        "MAJOR_CONTRACT",
        "GUIDANCE_RAISED",
    }
