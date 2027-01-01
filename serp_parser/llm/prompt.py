"""Prompt and output schema for page classification. Bump PROMPT_VERSION to force re-labeling."""

from __future__ import annotations

import json
import re

from ..extract import PageData

PROMPT_VERSION = "v6"

RELEVANT_TYPES = {"affiliate_review", "sponsored_media"}

SITE_TYPES = [
    "affiliate_review",   # casino reviews, ratings, top lists, bonus comparison sites -> relevant
    "sponsored_media",    # paid/sponsored casino ranking on a news or media site -> relevant
    "parasite_seo",       # casino ranking planted on an unrelated, expired or hacked domain -> not relevant
    "casino_operator",    # an actual casino / sportsbook brand site -> not relevant
    "news_media",         # news outlets and general media articles -> not relevant
    "encyclopedia",       # Wikipedia and similar reference sites -> not relevant
    "forum",              # Reddit, Q&A, user forums -> not relevant
    "government",         # regulators, government pages -> not relevant
    "other",              # anything else -> not relevant unless it clearly lists/reviews casinos
]

SYSTEM_PROMPT = """You label web pages for an iGaming affiliate team in Canada.
The team wants to buy placements (listings, reviews, banner/article slots) for its online casino brands
on third-party sites that rank in Google. Decide whether the page's site is a placement opportunity.

relevant = true ONLY for independent affiliate/review sites: casino reviews, rankings and "top N" lists,
bonus/free-spins comparison pages, payment-method casino guides that list and link to several casinos.
relevant = false for: casino or sportsbook operators themselves (even their own "best games" pages),
Wikipedia and other encyclopedias, news/media outlets reporting on gambling, forums and Q&A sites,
government and regulator sites, app stores, and pages unrelated to online casinos.
A media or sports brand that runs a dedicated casino-review section with ranked casinos and
"Play now" / "Visit" links (e.g. covers.com, livescore.com, sportsline.com, rotowire.com, sports news sites
with a /casinos/ section) counts as affiliate_review: it is an affiliate, whoever owns it.
User-review platforms (Trustpilot) and B2B industry media are "other".

relevant must be true exactly when site_type is affiliate_review or sponsored_media, and false otherwise.

Two cases that need one consistent rule:
- sponsored_media (relevant = true): a casino ranking on a newspaper or media domain published as
  sponsored / advertisement / branded content (URL or page says "sponsored", "advertisement",
  "this content was produced by ..."). The outlet sells these slots, so it IS a placement opportunity,
  no matter which advertiser bought the current article or how many operators it promotes.
  Regular news reporting about gambling (no ranking of casinos to play at) stays news_media, not relevant.
- parasite_seo (relevant = false): a casino ranking hosted on a domain whose own business has nothing to do
  with gambling or media (a clinic, a construction firm, a care home, a personal portfolio), typically
  an expired or hijacked domain. The site owner is not the publisher and the contacts on the site belong
  to the original business, so this is not a placement partner. Say so in the reason.

brands: casino/sportsbook brands that the page actually names (rankings, reviews, bonus tables, links).
Copy names as they are written on the page. Do not add brands that are not in the provided content.
Do not list payment methods (Interac, Visa), game studios (NetEnt, Pragmatic Play) or regulators.

contact_email / contact_url: pick ONLY from the candidate lists given to you. Prefer addresses meant
for advertising/partnerships/editorial ("ads@", "partners@", "editor@", "write for us"), then a general
contact. Use an empty string when there is no suitable candidate. Never invent an address.

confidence: 0..1, how sure you are about `relevant`.
reason: one or two short sentences in {language} explaining the decision, citing what you saw on the page.
page_blocked: true if the provided content is not the real page (bot check such as Cloudflare
"Just a moment...", access denied / geo-block, error or empty page). Still fill the other fields
from the SERP title/snippet and the domain, with confidence <= 0.5.
Never leave reason empty. If the page content is empty or an error page, say so and set confidence <= 0.3.
"""

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "page_blocked": {"type": "boolean"},
        "site_type": {"type": "string", "enum": SITE_TYPES},
        "relevant": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
        "brands": {"type": "array", "items": {"type": "string"}},
        "contact_email": {"type": "string"},
        "contact_url": {"type": "string"},
    },
    "required": ["page_blocked", "site_type", "relevant", "confidence", "reason", "brands", "contact_email", "contact_url"],
    "additionalProperties": False,
}


_SPONSORED_URL = re.compile(r"/(sponsored|advertorial|branded-content|partner-content|paid-content|brandvoice)/", re.I)


def url_looks_sponsored(url: str) -> bool:
    return bool(_SPONSORED_URL.search(url))


def system_prompt(language: str = "Russian") -> str:
    return SYSTEM_PROMPT.replace("{language}", language)


def build_user_message(page: PageData, serp_title: str, serp_snippet: str, emails: list[str],
                       contact_urls: list[str], max_chars: int) -> str:
    """Compact page digest. Structured parts first, body text last and truncated."""
    def links(items, n):
        return [f"{l.anchor or '-'} -> {l.href}" for l in items[:n]]

    payload = {
        "url": page.url,
        "serp_title": serp_title,
        "serp_snippet": serp_snippet,
        "page_title": page.title,
        "meta_description": page.description,
        "headings": page.headings[:40],
        "tables": [t[:1500] for t in page.tables[:3]],
        "affiliate_style_links": links(page.affiliate_links, 30),
        "outbound_links": links(page.outbound_links, 20),
        "candidate_emails": emails,
        "candidate_contact_urls": contact_urls,
        "hints": {"url_looks_sponsored": url_looks_sponsored(page.url)},
    }
    head = json.dumps(payload, ensure_ascii=False, indent=1)
    budget = max(1000, max_chars - len(head))
    return f"{head}\n\nPAGE TEXT (truncated):\n{page.text[:budget]}"


def build_snippet_message(url: str, serp_title: str, serp_snippet: str) -> str:
    return json.dumps({
        "url": url,
        "serp_title": serp_title,
        "serp_snippet": serp_snippet,
        "note": "The page itself could not be downloaded. Judge from the SERP title/snippet and the domain only; "
                "keep confidence at or below 0.5; return empty brands and contacts.",
        "candidate_emails": [],
        "candidate_contact_urls": [],
        "hints": {"url_looks_sponsored": url_looks_sponsored(url)},
    }, ensure_ascii=False, indent=1)
