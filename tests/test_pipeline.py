"""End-to-end run on fixtures: idempotency, position history, caching of labels."""

from serp_parser.db import Database
from serp_parser.pipeline import Pipeline
from serp_parser.reports import position_history, serp_rows, site_rows


def _count(db, sql, *params):
    return db.query(sql, params)[0][0]


def test_rerun_same_day_does_not_duplicate(mock_settings):
    db = Database(mock_settings.db_path)
    p = Pipeline(mock_settings, db)
    s1 = p.run(run_date="2026-12-01", export=False)
    assert s1.results == 100 and s1.errors == 0
    first_labeled = s1.labeled
    s2 = p.run(run_date="2026-12-01", export=False)
    assert _count(db, "SELECT COUNT(*) FROM serp_results") == 100
    assert _count(db, "SELECT COUNT(*) FROM serp_raw") == 10
    # Second run labels only what is not cached (the page that failed to download is retried).
    assert s2.new_urls < first_labeled
    assert _count(db, "SELECT COUNT(*) FROM runs") == 2


def test_new_day_extends_history(mock_settings):
    db = Database(mock_settings.db_path)
    p = Pipeline(mock_settings, db)
    p.run(run_date="2026-12-01", export=False)
    p.run(run_date="2026-12-02", export=False)
    assert _count(db, "SELECT COUNT(DISTINCT run_date) FROM serp_results") == 2
    assert _count(db, "SELECT COUNT(*) FROM serp_results") == 200
    header, rows = position_history(db)
    assert header[-3:] == ["2026-12-01", "2026-12-02", "change"]
    assert rows


def test_labels_are_grounded(mock_settings):
    db = Database(mock_settings.db_path)
    Pipeline(mock_settings, db).run(run_date="2026-12-01", export=False)
    sites = {r["domain"]: r for r in site_rows(db)}
    assert sites["bestcasinos-canada.test"]["relevant"] == "yes"
    assert sites["bestcasinos-canada.test"]["contact_email"] == "partners@bestcasinos-canada.test"
    # e-mail found on the linked contact page, written as "name [at] domain [dot] tld"
    assert sites["interac-casino-guide.test"]["contact_email"] == "advertising@interac-casino-guide.test"
    assert sites["interac-casino-guide.test"]["contact_source"] == "contact_page"
    assert sites["wikipedia.org"]["relevant"] == "no"
    assert sites["jackpotcity.com"]["site_type"] == "casino_operator"
    assert sites["broken-reviews.test"]["fetch_status"] == "fetch_failed"
    assert sites["broken-reviews.test"]["label_source"] == "snippet"
    assert "Jackpot City" in sites["bestcasinos-canada.test"]["brands"]
    assert len(serp_rows(db, "2026-12-01")) == 100


def test_hallucinated_brands_are_dropped(mock_settings):
    from serp_parser.extract import extract
    from serp_parser.llm import LabelResult

    page = extract("https://x.test/", "<html><body><h1>Top casinos</h1><p>We like Betway and PlayOJO.</p>"
                                      + "<p>filler</p>" * 300 + "</body></html>")
    res = LabelResult("affiliate_review", True, 0.9, "", brands=["Betway", "Play OJO", "Jackpot City"])
    assert Pipeline._verify_brands(res, page) == {"Betway", "PlayOJO"}
