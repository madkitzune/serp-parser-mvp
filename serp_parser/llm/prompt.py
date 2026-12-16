"""Prompt and output schema for page classification. Bump PROMPT_VERSION to force re-labeling."""

from __future__ import annotations

import json

from ..extract import PageData

PROMPT_VERSION = "v3"

SITE_TYPES = [
    "affiliate_review",   # casino reviews, ratings, top lists, bonus comparison sites -> relevant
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
A media brand that runs a dedicated casino-review section with ranked casinos and "Play now" links
counts as affiliate_review.

brands: casino/sportsbook brands that the page actually names (rankings, reviews, bonus tables, links).
Copy names as they are written on the page. Do not add brands that are not in the provided content.
Do not list payment methods (Interac, Visa), game studios (NetEnt, Pragmatic Play) or regulators.

contact_email / contact_url: pick ONLY from the candidate lists given to you. Prefer addresses meant
for advertising/partnerships/editorial ("ads@", "partners@", "editor@", "write for us"), then a general
contact. Use an empty string when there is no suitable candidate. Never invent an address.

confidence: 0..1, how sure you are about `relevant`.
reason: one or two short sentences in {language} explaining the decision, citing what you saw on the page.
"""

OUTPUT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "site_type": {"type": "string", "enum": SITE_TYPES},
        "relevant": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
        "brands": {"type": "array", "items": {"type": "string"}},
        "contact_email": {"type": "string"},
        "contact_url": {"type": "string"},
    },
    "required": ["site_type", "relevant", "confidence", "reason", "brands", "contact_email", "contact_url"],
    "additionalProperties": False,
}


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
    }, ensure_ascii=False, indent=1)
