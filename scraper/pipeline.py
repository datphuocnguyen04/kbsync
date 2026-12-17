"""Scrape step: Zendesk -> clean Markdown files -> chunks (stateless; safe in a fresh container)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .chunk import Chunk, chunk_article
from .fetch import iter_articles, search_articles
from .save import MANIFEST_NAME, assign_filename, render_article, save_manifest, sha256

log = logging.getLogger(__name__)


@dataclass
class ScrapeResult:
    local: dict[str, tuple[str, list[Chunk]]] = field(default_factory=dict)  # article_id -> (slug, chunks)
    live_ids: set[str] = field(default_factory=set)  # every published article id in Zendesk
    failed: int = 0

    @property
    def chunk_count(self) -> int:
        return sum(len(chunks) for _, chunks in self.local.values())


def scrape(out_dir: Path, limit: int | None = None, include_queries: list[str] | None = None) -> ScrapeResult:
    result = ScrapeResult()
    everything = list(iter_articles())  # full list every run: needed to tell "deleted" from "not scraped"
    result.live_ids = {str(a["id"]) for a in everything}
    selected = everything[:limit] if limit else everything

    have = {a["id"] for a in selected}
    for query in include_queries or []:
        for hit in search_articles(query):
            if hit["id"] not in have:
                log.info("include %r -> %s", query, hit["title"])
                selected.append(hit)
                have.add(hit["id"])

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in list(out_dir.glob("*.md")) + [out_dir / MANIFEST_NAME]:
        old.unlink(missing_ok=True)

    manifest: dict = {}
    taken: set[str] = set()
    for article in sorted(selected, key=lambda a: a["id"]):  # stable file names across runs
        key = str(article["id"])
        try:
            md = render_article(article)
            name = assign_filename(article, manifest, taken)
            (out_dir / name).write_text(md, encoding="utf-8", newline="\n")
            manifest[key] = {
                "file": name,
                "title": article["title"].strip(),
                "url": article["html_url"],
                "updated_at": article.get("updated_at"),
                "sha256": sha256(md),
            }
            result.local[key] = (Path(name).stem, chunk_article(md))
        except Exception:
            result.failed += 1
            log.exception("failed to convert article %s", key)
    save_manifest(out_dir, manifest)
    log.info("scraped %d articles (%d published in Zendesk) -> %d chunks, %d failed",
             len(result.local), len(result.live_ids), result.chunk_count, result.failed)
    return result
