from serp_parser.extract import clean_emails, contact_page_priority, extract, is_affiliate_link, Link

HTML = """<html><head><title>Best Casinos</title><meta name="description" content="Top list"></head><body>
<nav><a href="/contact-us/">Contact</a></nav>
<h1>Best Online Casinos Canada</h1>
<table><tr><th>Casino</th></tr><tr><td>Jackpot City</td><td><a href="/go/jackpot-city">Play now</a></td></tr></table>
<a href="https://track.example-aff.com/click?btag=1">Visit site</a>
<a href="https://news.example.com/story">Some story</a>
<p>Advertising: ads [at] review-site [dot] com. Logo: logo@2x.png</p>
<footer><a href="mailto:partners@review-site.com?subject=hi">Partners</a> <a href="/write-for-us">Write for us</a></footer>
</body></html>"""


def test_extract_collects_contacts_links_and_text():
    page = extract("https://www.review-site.com/best", HTML)
    assert page.title == "Best Casinos"
    assert "Best Online Casinos Canada" in page.headings
    assert set(page.emails) == {"partners@review-site.com", "ads@review-site.com"}
    contact_hrefs = {l.href for l in page.contact_links}
    assert "https://www.review-site.com/write-for-us" in contact_hrefs
    aff = {l.href for l in page.affiliate_links}
    assert "https://www.review-site.com/go/jackpot-city" in aff
    assert "https://track.example-aff.com/click?btag=1" in aff
    assert [l.href for l in page.outbound_links] == ["https://news.example.com/story"]
    assert "Jackpot City" in page.tables[0]


def test_clean_emails_drops_junk_and_dupes():
    assert clean_emails(["A@Site.com", "a@site.com", "img@2x.png", "noreply@site.com", "x@example.com"]) == ["a@site.com"]


def test_affiliate_detection():
    assert is_affiliate_link("https://site.com/visit/casumo/", "Casumo", "site.com")
    assert is_affiliate_link("https://casino.com/?btag=55", "", "site.com")
    assert not is_affiliate_link("https://site.com/blog/post", "Read more", "site.com")


def test_write_for_us_beats_generic_contact():
    links = [Link("https://s.com/contact", "Contact", "s.com"), Link("https://s.com/write-for-us", "Write for us", "s.com")]
    assert sorted(links, key=contact_page_priority)[0].href.endswith("write-for-us")


def test_cloudflare_challenge_is_detected():
    from serp_parser.fetch import looks_blocked
    cf = "<html><head><title>Just a moment...</title></head><body>" + "<div>x</div>" * 400 + \
         "<p>Performing security verification</p></body></html>"
    assert looks_blocked(cf)
    assert not looks_blocked("<html><body>" + "<p>Real casino review text here.</p>" * 200 + "</body></html>")
