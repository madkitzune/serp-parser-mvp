"""SERP provider interface. Swapping SerpApi for Serper/DataForSEO is one new class."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from ..config import Settings
from ..urls import is_http_url, registered_domain


@dataclass
class SerpResult:
    position: int
    url: str
    domain: str
    title: str = ""
    snippet: str = ""

    def as_dict(self) -> dict:
        return {"position": self.position, "url": self.url, "domain": self.domain,
                "title": self.title, "snippet": self.snippet}


class SerpProvider(Protocol):
    name: str

    def search(self, keyword: str) -> tuple[list[SerpResult], dict]:
        """Return (organic top-N results, raw provider JSON)."""


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


# Shared retry policy for paid SERP APIs: 4 attempts, exponential backoff, only on transient errors.
api_retry = retry(
    retry=retry_if_exception(_retryable),
    stop=stop_after_attempt(4),
    wait=wait_exponential(multiplier=1.5, min=2, max=30),
    reraise=True,
)


def organic_to_results(items: list[dict], depth: int, link_key: str = "link") -> list[SerpResult]:
    """Keep organic results only, renumber 1..N in SERP order, drop non-http links."""
    out: list[SerpResult] = []
    for item in items:
        url = item.get(link_key) or ""
        if not is_http_url(url):
            continue
        out.append(SerpResult(position=len(out) + 1, url=url, domain=registered_domain(url),
                              title=item.get("title") or "", snippet=item.get("snippet") or ""))
        if len(out) >= depth:
            break
    return out


def build_provider(settings: Settings) -> SerpProvider:
    if settings.serp_provider == "serpapi":
        from .serpapi import SerpApiProvider
        return SerpApiProvider(settings)
    if settings.serp_provider == "serper":
        from .serper import SerperProvider
        return SerperProvider(settings)
    if settings.serp_provider == "mock":
        from .mock import MockSerpProvider
        return MockSerpProvider(settings)
    raise ValueError(f"Unknown SERP_PROVIDER: {settings.serp_provider!r}")
