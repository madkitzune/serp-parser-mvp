"""Turn raw HTML into the compact, LLM-friendly facts we need: text, headings, links, contacts."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .urls import hostname, is_http_url, registered_domain

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
_EMAIL_JUNK = re.compile(
    r"(\.(png|jpe?g|gif|webp|svg|css|js)$|@(example|domain|email|sentry|wixpress|sentry-next)\.|"
    r"^(u00|x22)|noreply|no-reply|donotreply)",
    re.I,
)
CONTACT_RE = re.compile(
    r"(contact|write[-_ ]?for[-_ ]?us|advertis|partner(ship)?s?|work[-_ ]?with[-_ ]?us|"
    r"submit[-_ ]?(a[-_ ]?)?guest|guest[-_ ]?post|about[-_ ]?us|media[-_ ]?kit|sponsor)",
    re.I,
)
# Typical affiliate "cloaked" link shapes: /go/brand, /visit/brand, /out/..., /recommends/..., ?aff=
AFFILIATE_PATH_RE = re.compile(
    r"/(go|visit|out|recommends?|refer|redirect|link|click|play|track|exit|aff|affiliate)/", re.I
)
AFFILIATE_QUERY_RE = re.compile(r"[?&](aff|affid|affiliate|btag|ref|tracking|clickid|campaign)=", re.I)
AFFILIATE_ANCHOR_RE = re.compile(r"\b(play now|visit( site| casino)?|claim( bonus)?|get bonus|sign up|join now|play here)\b", re.I)


@dataclass
class Link:
    href: str
    anchor: str
    domain: str


@dataclass
class PageData:
    url: str
    title: str = ""
    description: str = ""
    headings: list[str] = field(default_factory=list)
    text: str = ""
    tables: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    contact_links: list[Link] = field(default_factory=list)
    outbound_links: list[Link] = field(default_factory=list)
    affiliate_links: list[Link] = field(default_factory=list)

    @property
    def text_lower(self) -> str:
        return " ".join([self.title, self.description, *self.headings, self.text]).lower()


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def clean_emails(candidates: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for raw in candidates:
        e = unquote(raw).strip().strip(".").lower()
        if EMAIL_RE.fullmatch(e) and not _EMAIL_JUNK.search(e):
            seen.setdefault(e, None)
    return list(seen)


def _deobfuscate(text: str) -> str:
    """'info [at] site [dot] com' -> 'info@site.com' (common anti-spam spelling)."""
    text = re.sub(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", "@", text, flags=re.I)
    return re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", text, flags=re.I)


def is_affiliate_link(href: str, anchor: str, page_domain: str) -> bool:
    parts = urlsplit(href)
    internal = registered_domain(href) == page_domain
    if AFFILIATE_PATH_RE.search(parts.path + "/") or AFFILIATE_QUERY_RE.search("?" + parts.query):
        return True
    # External link with a call-to-action anchor ("Play now", "Claim bonus") is almost always a brand link.
    return not internal and bool(AFFILIATE_ANCHOR_RE.search(anchor))


def extract(url: str, html: str, max_links: int = 400) -> PageData:
    soup = BeautifulSoup(html, "lxml")
    page_domain = registered_domain(url)
    data = PageData(url=url)

    data.title = _clean(soup.title.get_text()) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    if meta and meta.get("content"):
        data.description = _clean(meta["content"])

    # Links are collected before we strip nav/footer: contacts usually live in the footer.
    emails: list[str] = []
    seen_href: set[str] = set()
    for a in soup.find_all("a", href=True)[: max_links * 3]:
        href_raw = a["href"].strip()
        anchor = _clean(a.get_text(" "))[:120]
        if href_raw.lower().startswith("mailto:"):
            emails.append(href_raw[7:].split("?")[0])
            continue
        href = urljoin(url, href_raw)
        if not is_http_url(href) or href in seen_href:
            continue
        seen_href.add(href)
        link = Link(href=href, anchor=anchor, domain=registered_domain(href))
        same_site = link.domain == page_domain
        if same_site and (CONTACT_RE.search(urlsplit(href).path) or CONTACT_RE.search(anchor)):
            data.contact_links.append(link)
        if is_affiliate_link(href, anchor, page_domain):
            data.affiliate_links.append(link)
        elif not same_site:
            data.outbound_links.append(link)

    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form"]):
        tag.decompose()

    data.headings = [h for h in (_clean(t.get_text(" ")) for t in soup.find_all(["h1", "h2", "h3"])) if h][:60]
    for table in soup.find_all("table")[:5]:
        rows = []
        for tr in table.find_all("tr")[:15]:
            cells = [_clean(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            data.tables.append("\n".join(rows))

    body = soup.body or soup
    full_text = _clean(body.get_text(" "))
    emails += EMAIL_RE.findall(_deobfuscate(full_text))
    data.emails = clean_emails(emails)

    for tag in body.find_all(["nav", "footer", "header", "aside"]):
        tag.decompose()
    data.text = _clean(body.get_text(" ")) or full_text

    data.contact_links = data.contact_links[:10]
    data.affiliate_links = data.affiliate_links[:60]
    data.outbound_links = data.outbound_links[:60]
    return data


def contact_page_priority(link: Link) -> int:
    """Lower is better: 'write for us' / advertise beat a generic contact page, which beats 'about'."""
    s = (link.href + " " + link.anchor).lower()
    if re.search(r"write[-_ ]?for[-_ ]?us|advertis|guest|partner|media[-_ ]?kit|sponsor|work[-_ ]?with", s):
        return 0
    if "contact" in s:
        return 1
    return 2


def same_host(a: str, b: str) -> bool:
    return hostname(a) == hostname(b)
