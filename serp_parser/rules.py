"""Cheap deterministic labels for domains whose class is obvious, so we don't pay an LLM call for them.

Only clear-cut cases live here. Everything else (including casino operators, which are easy
to confuse with review sites) goes to the LLM.
"""

from __future__ import annotations

from .brands import brand_for_domain
from .urls import hostname, registered_domain

NON_RELEVANT_DOMAINS: dict[str, tuple[str, str]] = {
    "wikipedia.org": ("encyclopedia", "Wikipedia: encyclopedic reference, paid placements are not possible."),
    "youtube.com": ("video_platform", "YouTube: video platform, not a site where an article placement can be bought."),
    "reddit.com": ("forum", "Reddit: user forum, no editorial placements."),
    "quora.com": ("forum", "Quora: Q&A platform, no editorial placements."),
    "facebook.com": ("social", "Social network page."),
    "instagram.com": ("social", "Social network page."),
    "x.com": ("social", "Social network page."),
    "twitter.com": ("social", "Social network page."),
    "linkedin.com": ("social", "Social network page."),
    "tiktok.com": ("social", "Social network page."),
    "apple.com": ("app_store", "App store listing."),
    "canada.ca": ("government", "Government of Canada website."),
    "ontario.ca": ("government", "Government of Ontario website."),
    "agco.ca": ("regulator", "Alcohol and Gaming Commission of Ontario: regulator."),
    "igamingontario.ca": ("regulator", "iGaming Ontario: regulator / operator registry."),
}

NON_RELEVANT_HOSTS: dict[str, tuple[str, str]] = {
    "play.google.com": ("app_store", "Google Play app listing."),
    "apps.apple.com": ("app_store", "App Store listing."),
}


def rule_label(url: str) -> dict | None:
    host = hostname(url)
    domain = registered_domain(url)
    hit = NON_RELEVANT_HOSTS.get(host) or NON_RELEVANT_DOMAINS.get(domain)
    if hit is None and domain.endswith(".gc.ca"):
        hit = ("government", "Canadian government website.")
    if hit is None:
        operator = brand_for_domain(domain)
        if operator:
            hit = ("casino_operator", f"Official site of the casino brand {operator}: an operator, not a placement partner.")
    if hit is None:
        return None
    site_type, reason = hit
    return {"relevant": 0, "site_type": site_type, "confidence": 0.99, "reason": reason}
