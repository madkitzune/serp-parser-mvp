"""SerpApi (serpapi.com): supports device=mobile, google_domain and location natively."""

from __future__ import annotations

import httpx

from ..config import Settings
from .base import SerpResult, api_retry, organic_to_results


class SerpApiProvider:
    name = "serpapi"
    endpoint = "https://serpapi.com/search.json"

    def __init__(self, settings: Settings):
        if not settings.serpapi_key:
            raise ValueError("SERPAPI_API_KEY is not set")
        self.s = settings
        self.client = httpx.Client(timeout=60)

    @api_retry
    def _get(self, params: dict) -> dict:
        resp = self.client.get(self.endpoint, params=params)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error") and "hasn't returned any results" not in data["error"]:
            raise RuntimeError(f"SerpApi error: {data['error']}")
        return data

    def search(self, keyword: str) -> tuple[list[SerpResult], dict]:
        params = {
            "engine": "google",
            "q": keyword,
            "google_domain": self.s.serp_google_domain,
            "gl": self.s.serp_country,
            "hl": self.s.serp_language,
            "location": self.s.serp_location,
            "device": self.s.serp_device,
            "num": max(self.s.serp_depth, 10),
            "api_key": self.s.serpapi_key,
        }
        data = self._clean(self._get(params))
        organic = list(data.get("organic_results") or [])
        # Google's first page often has only 8-9 organic results (the rest are ads, apps, "People also ask").
        # The task asks for the top 10 positions, so take the missing ones from page 2.
        if self.s.serp_fill_to_depth and len(organic) < self.s.serp_depth and data.get("serpapi_pagination", {}).get("next"):
            page2 = self._clean(self._get({**params, "start": 10}))
            organic += page2.get("organic_results") or []
            data["page_2"] = {"organic_results": page2.get("organic_results") or []}
        return organic_to_results(organic, self.s.serp_depth), data

    @staticmethod
    def _clean(data: dict) -> dict:
        data.pop("search_parameters", None)  # never persist the API key echo
        if "search_metadata" in data:
            data["search_metadata"].pop("json_endpoint", None)
        return data
