from serp_parser.brands import brand_for_domain, canonical_name, find_known_brands, occurs_in
from serp_parser.rules import rule_label
from serp_parser.urls import normalize_url, registered_domain


def test_canonical_names():
    assert canonical_name("jackpot city casino") == "Jackpot City"
    assert canonical_name("LeoVegas Casino") == "LeoVegas"
    assert canonical_name("Some New Casino") == "Some New Casino"


def test_occurs_in_needs_literal_mention():
    text = "our top pick is jackpot city, then spin casino."
    assert occurs_in("Jackpot City", text)
    assert occurs_in("JackpotCity", text)  # alias of a known brand
    assert not occurs_in("Betway", text)
    assert find_known_brands("Play at LeoVegas or bet365 today") == ["LeoVegas", "bet365"]


def test_brand_for_domain():
    assert brand_for_domain("https://www.jackpotcity.com/ca/") == "Jackpot City"
    assert brand_for_domain("casino.org") is None


def test_rules():
    assert rule_label("https://en.wikipedia.org/wiki/Online_gambling")["site_type"] == "encyclopedia"
    assert rule_label("https://www.spincasino.com/ca")["site_type"] == "casino_operator"
    assert rule_label("https://www.casino.org/ca/") is None


def test_urls():
    assert registered_domain("https://news.bbc.co.uk/x") == "bbc.co.uk"
    assert normalize_url("HTTPS://Site.com/a?utm_source=x&id=1#top") == "https://site.com/a?id=1"


def test_brand_dedupe():
    from serp_parser.brands import dedupe
    assert dedupe({"Lucky Riches", "Luckyriches", "Lucky Riches Casino", "Betway"}) == {"Lucky Riches Casino", "Betway"}


def test_relevance_follows_site_type():
    from serp_parser.llm import parse_label
    assert parse_label({"site_type": "other", "relevant": True, "confidence": 0.8, "reason": "x"}).relevant is False
    assert parse_label({"site_type": "sponsored_media", "relevant": False, "confidence": 0.8, "reason": "x"}).relevant
