"""Fetch published articles from the OptiSigns Zendesk Help Center API."""
from __future__ import annotations

import logging
from collections.abc import Iterator

import requests

BASE_URL = "https://support.optisigns.com"
LIST_URL = f"{BASE_URL}/api/v2/help_center/en-us/articles.json"
HEADERS = {"User-Agent": "help-center-markdown-scraper/1.0", "Accept": "application/json"}
TIMEOUT = 30

log = logging.getLogger(__name__)


def iter_articles(limit: int | None = None, per_page: int = 100) -> Iterator[dict]:
    """Yield published articles, newest-updated first, up to `limit`."""
    url: str | None = LIST_URL
    params: dict | None = {"per_page": per_page, "sort_by": "updated_at", "sort_order": "desc"}
    yielded = 0
    with requests.Session() as session:
        session.headers.update(HEADERS)
        while url:
            resp = session.get(url, params=params, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            params = None  # next_page already carries the query string
            for article in data.get("articles", []):
                if article.get("draft") or not (article.get("body") or "").strip():
                    log.info("skip %s (draft or empty body)", article.get("id"))
                    continue
                yield article
                yielded += 1
                if limit is not None and yielded >= limit:
                    return
            url = data.get("next_page")


def search_articles(query: str, count: int = 1) -> list[dict]:
    """Top `count` published matches from the Help Center search API (full article objects)."""
    resp = requests.get(
        f"{BASE_URL}/api/v2/help_center/articles/search.json",
        params={"query": query, "locale": "en-us", "per_page": max(count * 3, 10)},
        headers=HEADERS,
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    hits = [a for a in resp.json().get("results", []) if not a.get("draft") and (a.get("body") or "").strip()]
    return hits[:count]
