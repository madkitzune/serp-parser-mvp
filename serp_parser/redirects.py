"""Bonus: follow affiliate redirects (/go/brand, /visit/..., tracker domains) to see which casino they lead to."""

from __future__ import annotations

import re
from urllib.parse import urljoin

import httpx

from .brands import brand_for_domain, canonical_name, find_known_brands
from .config import Settings
from .extract import Link
from .urls import registered_domain

_META_REFRESH = re.compile(r"""<meta[^>]+http-equiv=["']?refresh["']?[^>]+content=["']?\d+\s*;\s*url=([^"'>\s]+)""", re.I)
_JS_LOCATION = re.compile(r"""(?:window\.)?location(?:\.href)?\s*=\s*["']([^"']+)["']""", re.I)


class RedirectResolver:
    def __init__(self, settings: Settings):
        self.s = settings
        self.client = httpx.Client(
            timeout=httpx.Timeout(12, connect=6),
            follow_redirects=True,
            max_redirects=10,
            headers={"User-Agent": settings.user_agent, "Accept-Language": "en-CA,en;q=0.9"},
        )

    def close(self) -> None:
        self.client.close()

    def resolve(self, link: Link) -> dict:
        row = {"href": link.href, "anchor": link.anchor, "hops": 0}
        try:
            url = link.href
            hops = 0
            for _ in range(3):  # HTTP redirects + up to 2 HTML/JS redirects
                with self.client.stream("GET", url) as resp:
                    hops += len(resp.history)
                    url = str(resp.url)
                    body = ""
                    if "html" in resp.headers.get("content-type", ""):
                        for chunk in resp.iter_text():
                            body += chunk
                            if len(body) > 30000:
                                break
                nxt = _META_REFRESH.search(body) or (_JS_LOCATION.search(body) if len(body) < 5000 else None)
                if not nxt:
                    break
                url = urljoin(url, nxt.group(1))
                hops += 1
            row.update(final_url=url, final_domain=registered_domain(url), hops=hops, status="resolved")
        except Exception as exc:  # noqa: BLE001 - one broken tracker must not stop the page
            row.update(status="failed", final_url=None, final_domain=None)
            row["error"] = f"{type(exc).__name__}: {str(exc)[:150]}"
        row["brand"] = self._brand(link, row.get("final_domain"))
        return row

    @staticmethod
    def _brand(link: Link, final_domain: str | None) -> str | None:
        if final_domain:
            known = brand_for_domain(final_domain)
            if known:
                return known
        from_anchor = find_known_brands(link.anchor + " " + link.href.replace("-", " ").replace("/", " "))
        if from_anchor:
            return canonical_name(from_anchor[0])
        return None


def pick_links_to_resolve(links: list[Link], limit: int) -> list[Link]:
    """One link per distinct target path; prefer links whose anchor/path names a brand."""
    seen: set[str] = set()
    picked: list[Link] = []
    for link in sorted(links, key=lambda l: 0 if find_known_brands(l.anchor + " " + l.href) else 1):
        key = link.href.split("?")[0].rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        picked.append(link)
        if len(picked) >= limit:
            break
    return picked
