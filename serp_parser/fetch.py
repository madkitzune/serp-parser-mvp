"""Page download with a fallback chain: plain HTTP -> Jina Reader -> (optional) headless Chromium.

A page that no method could load is reported as `fetch_failed`; the pipeline never guesses
a label for content it has not seen.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from .config import PROJECT_ROOT, Settings
from .urls import hostname

log = logging.getLogger(__name__)

_BLOCK_MARKERS = re.compile(
    r"(cf-chl|challenge-platform|just a moment\.\.\.|attention required|access denied|"
    r"captcha|are you a robot|enable javascript and cookies|performing security verification|"
    r"verify you are human|checking your browser|cf-turnstile|ddos protection by)",
    re.I,
)


@dataclass
class FetchResult:
    url: str
    status: str  # ok | fetch_failed
    final_url: str | None = None
    method: str | None = None
    http_status: int | None = None
    html: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class BlockedError(Exception):
    """The site answered, but with a bot wall or an empty shell instead of content."""


def _transient(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {408, 425, 429, 500, 502, 503, 504}
    return isinstance(exc, httpx.TransportError)


def looks_blocked(html: str) -> bool:
    if len(html) < 1500:
        return True
    head = html[:20000]
    visible = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", head))
    return bool(_BLOCK_MARKERS.search(head)) and len(visible.split()) < 300


class PageFetcher:
    def __init__(self, settings: Settings):
        self.s = settings
        self.client = httpx.Client(
            timeout=httpx.Timeout(settings.fetch_timeout, connect=10),
            follow_redirects=True,
            max_redirects=8,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-CA,en;q=0.9",
            },
        )

    def close(self) -> None:
        self.client.close()

    # -- individual methods --------------------------------------------------
    @retry(retry=retry_if_exception(_transient), stop=stop_after_attempt(3),
           wait=wait_exponential(multiplier=1, min=1, max=10), reraise=True)
    def _httpx(self, url: str) -> FetchResult:
        resp = self.client.get(url)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "xml" not in ctype:
            raise BlockedError(f"non-HTML content-type: {ctype}")
        html = resp.text
        if looks_blocked(html):
            raise BlockedError("bot protection or empty page")
        return FetchResult(url, "ok", str(resp.url), "httpx", resp.status_code, html)

    @retry(retry=retry_if_exception(_transient), stop=stop_after_attempt(2),
           wait=wait_exponential(multiplier=2, min=2, max=15), reraise=True)
    def _jina(self, url: str, engine: str | None = None) -> FetchResult:
        headers = {"X-Return-Format": "html"}
        if engine:
            headers["X-Engine"] = engine  # "browser": Jina renders the page in a real browser
        if self.s.jina_api_key:
            headers["Authorization"] = f"Bearer {self.s.jina_api_key}"
        resp = self.client.get(f"https://r.jina.ai/{url}", headers=headers, timeout=60)
        resp.raise_for_status()
        html = resp.text
        if looks_blocked(html):
            raise BlockedError("Jina Reader returned a blocked/empty page")
        return FetchResult(url, "ok", url, f"jina-{engine}" if engine else "jina", resp.status_code, html)

    def _playwright(self, url: str) -> FetchResult:
        from playwright.sync_api import sync_playwright  # optional dependency

        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(**p.devices["Pixel 7"])
                resp = page.goto(url, wait_until="domcontentloaded", timeout=self.s.fetch_timeout * 1000)
                page.wait_for_timeout(2500)
                html = page.content()
                if looks_blocked(html):
                    raise BlockedError("headless browser got a blocked/empty page")
                return FetchResult(url, "ok", page.url, "playwright", resp.status if resp else None, html)
            finally:
                browser.close()

    # -- public ----------------------------------------------------------------
    def fetch(self, url: str) -> FetchResult:
        methods = [("httpx", self._httpx)]
        if self.s.use_jina_fallback:
            methods.append(("jina", self._jina))
            methods.append(("jina-browser", lambda u: self._jina(u, engine="browser")))
        if self.s.use_playwright_fallback:
            methods.append(("playwright", self._playwright))

        errors: list[str] = []
        http_status: int | None = None
        for name, method in methods:
            try:
                return method(url)
            except httpx.HTTPStatusError as exc:
                http_status = http_status or exc.response.status_code
                errors.append(f"{name}: HTTP {exc.response.status_code}")
            except Exception as exc:  # noqa: BLE001 - every failure moves us to the next method
                errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:200]}")
            log.debug("fetch %s via %s failed: %s", url, name, errors[-1])
        return FetchResult(url, "fetch_failed", http_status=http_status, error=" | ".join(errors))


class MockFetcher:
    """Serves HTML fixtures from tests/fixtures/pages/<host>.html (used with SERP_PROVIDER=mock)."""

    def __init__(self, settings: Settings, root: Path = PROJECT_ROOT / "tests" / "fixtures" / "pages"):
        self.root = root

    def close(self) -> None:  # interface parity with PageFetcher
        pass

    def fetch(self, url: str) -> FetchResult:
        name = hostname(url)
        if url.rstrip("/").endswith("/contact"):
            name += "__contact"
        path = self.root / f"{name}.html"
        if not path.exists():
            return FetchResult(url, "fetch_failed", http_status=503, error="httpx: HTTP 503 | jina: BlockedError")
        return FetchResult(url, "ok", url, "mock", 200, path.read_text(encoding="utf-8"))


def build_fetcher(settings: Settings) -> PageFetcher | MockFetcher:
    return MockFetcher(settings) if settings.serp_provider == "mock" else PageFetcher(settings)
