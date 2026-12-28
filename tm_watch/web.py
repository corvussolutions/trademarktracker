"""Web and social search (spec section 5). Provider sits behind a small adapter so it can be swapped.
Google Custom Search JSON API is deliberately not used (closed to new customers, ends 2027-01-01)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from . import seed

log = logging.getLogger(__name__)

CONTEXT_WORDS = ["coaching", "consulting", "leadership", "podcast", "workshop", "wellness"]
SOCIAL_SITES = ["instagram.com", "linkedin.com", "youtube.com", "facebook.com", "tiktok.com"]
_TRACKING = ("utm_", "fbclid", "gclid", "mc_", "igshid", "ref", "si")


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    query: str


class SearchProvider(Protocol):
    def search(self, query: str, count: int) -> list[SearchResult]: ...


class BraveSearch:
    URL = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: str, timeout: int = 30):
        self.s = requests.Session()
        self.s.headers.update({"X-Subscription-Token": api_key, "Accept": "application/json",
                               "Accept-Encoding": "gzip"})
        self.timeout = timeout

    def search(self, query: str, count: int = 20) -> list[SearchResult]:
        for attempt in range(3):
            r = self.s.get(self.URL, params={"q": query, "count": min(count, 20), "country": "us"},
                           timeout=self.timeout)
            if r.status_code == 429 and attempt < 2:
                time.sleep(2 ** attempt + 1)
                continue
            r.raise_for_status()
            break
        data = r.json()
        out = []
        for item in (data.get("web") or {}).get("results") or []:
            out.append(SearchResult(item.get("title") or "", item.get("url") or "",
                                    item.get("description") or "", query))
        return out


def get_provider(name: str, api_key: str) -> SearchProvider:
    if name.lower() == "brave":
        return BraveSearch(api_key)
    raise ValueError(f"Unknown SEARCH_PROVIDER {name!r} (supported: brave)")


def build_queries(marks: dict[str, dict]) -> list[tuple[str | None, str]]:
    """(mark_key, query) pairs mirroring the knockout report sections. Logo has no text query."""
    out: list[tuple[str | None, str]] = []
    web_terms = {m["key"]: m["web_term"] for m in seed.MARKS if m.get("web_term")}
    extra = {m["key"]: m["web_queries"] for m in seed.MARKS if m.get("web_queries")}
    for key in marks:
        term = web_terms.get(key)
        if not term:
            continue
        out.append((key, f'"{term}"'))
        out += [(key, f'"{term}" {w}') for w in CONTEXT_WORDS]
        out += [(key, f'"{term}" site:{s}') for s in SOCIAL_SITES]
    out += [(None, q) for q in seed.EXTRA_WEB_QUERIES]
    # Rename-candidate queries go last, so a tight SEARCH_MAX_QUERIES cuts them before the registered marks.
    out += [(key, q) for key in marks for q in extra.get(key, [])]
    return out


def canonical_url(url: str) -> str:
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path = p.path.rstrip("/") or "/"
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
         if not k.lower().startswith(_TRACKING)]
    return urlunsplit(("https", host, path, urlencode(sorted(q)), ""))
