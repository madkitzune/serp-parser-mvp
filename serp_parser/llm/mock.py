"""Keyword-heuristic stand-in for the LLM. Lets the pipeline and the dashboard run without API keys.

It is intentionally simple and is NOT what the real labels are based on.
"""

from __future__ import annotations

import json
import re

from ..brands import find_known_brands
from . import LabelResult


class MockClassifier:
    provider = "mock"
    model = "heuristic"

    def classify(self, system: str, user: str) -> LabelResult:
        head, _, text = user.partition("\n\nPAGE TEXT (truncated):\n")
        meta = json.loads(head)
        blob = " ".join([meta.get("page_title") or meta.get("serp_title", ""), " ".join(meta.get("headings", [])),
                         text]).lower()
        affiliate_links = meta.get("affiliate_style_links") or []
        if re.search(r"\b(news|reported|regulator said|press release|announced)\b", blob) and len(affiliate_links) < 2:
            site_type, relevant, reason = "news_media", False, "Новостная статья о рынке, а не рейтинг казино."
        elif len(affiliate_links) >= 2 or re.search(r"\b(best|top \d+|review|rating|ranked)\b", blob):
            site_type, relevant, reason = ("affiliate_review", True,
                                           "Обзорник/рейтинг: список казино с бонусами и ссылками «Play now».")
        else:
            site_type, relevant, reason = "other", False, "Не похоже на сайт-обзорник казино."
        emails = meta.get("candidate_emails") or []
        urls = meta.get("candidate_contact_urls") or []
        return LabelResult(
            page_blocked=False, site_type=site_type, relevant=relevant, confidence=0.6 if relevant else 0.55,
            reason=f"[mock] {reason}", brands=find_known_brands(blob) if text else [],
            contact_email=emails[0] if emails else "", contact_url=urls[0] if urls else "",
        )
