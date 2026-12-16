"""Serper.dev: cheaper, but its API has no device parameter (results are desktop SERP).

Kept as an alternative provider; SerpApi is the default because the task requires mobile results.
"""

from __future__ import annotations

import httpx

from ..config import Settings
from .base import SerpResult, api_retry, organic_to_results


class SerperProvider:
    name = "serper"
    endpoint = "https://google.serper.dev/search"

    def __init__(self, settings: Settings):
        if not settings.serper_key:
            raise ValueError("SERPER_API_KEY is not set")
        self.s = settings
        self.client = httpx.Client(timeout=60, headers={"X-API-KEY": settings.serper_key})

    @api_retry
    def _post(self, body: dict) -> dict:
        resp = self.client.post(self.endpoint, json=body)
        resp.raise_for_status()
        return resp.json()

    def search(self, keyword: str) -> tuple[list[SerpResult], dict]:
        body = {
            "q": keyword,
            "gl": self.s.serp_country,
            "hl": self.s.serp_language,
            "location": self.s.serp_location,
            "num": max(self.s.serp_depth, 10),
        }
        data = self._post(body)
        return organic_to_results(data.get("organic") or [], self.s.serp_depth), data
