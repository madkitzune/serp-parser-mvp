"""URL and domain helpers."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import tldextract

# Use the bundled public-suffix snapshot: no network call on first use, deterministic in CI.
_extract = tldextract.TLDExtract(suffix_list_urls=())

_TRACKING_PARAMS = {"gclid", "fbclid", "msclkid", "srsltid", "ved", "usg"}


def registered_domain(url: str) -> str:
    """'https://www.casino.org/ca/x' -> 'casino.org'. Falls back to the hostname."""
    ext = _extract(url)
    if ext.domain and ext.suffix:
        return f"{ext.domain}.{ext.suffix}".lower()
    return (urlsplit(url).hostname or "").lower()


def hostname(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def normalize_url(url: str) -> str:
    """Canonical form used as the cache key: lower-case host, no fragment, no click-tracking params."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith("utm_")]
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower() or "https", (parts.netloc or "").lower(), path, urlencode(query), ""))


def is_http_url(url: str) -> bool:
    return urlsplit(url).scheme in {"http", "https"}
