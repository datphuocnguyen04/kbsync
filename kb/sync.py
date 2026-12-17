"""Decide and apply the delta between local chunks and the Gemini File Search store.

Identity of a chunk = sha256 of its text, stored as `chunk_sha` metadata on its store document.
- added:   article has no documents in the store -> upload all its chunks
- updated: some chunk shas differ -> upload only the new chunks, delete only the stale documents
- skipped: identical chunk set -> nothing
- deleted: article is in the store but no longer published in Zendesk -> delete its documents
Articles that still exist in Zendesk but were not scraped this run (e.g. --limit) are left alone.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from scraper.chunk import Chunk

log = logging.getLogger(__name__)

# article_id -> (file slug, chunks)
Local = dict[str, tuple[str, list[Chunk]]]
# article_id -> {chunk_sha: [document names]}
Remote = dict[str, dict[str, list[str]]]


@dataclass
class Delta:
    uploads: list[tuple[str, Chunk]] = field(default_factory=list)
    deletes: list[str] = field(default_factory=list)
    status: dict[str, str] = field(default_factory=dict)  # article_id -> added|updated|skipped|deleted|kept

    def count(self, state: str) -> int:
        return sum(1 for s in self.status.values() if s == state)


def plan_delta(local: Local, remote: Remote, live_ids: set[str]) -> Delta:
    delta = Delta()
    for aid, (slug, chunks) in local.items():
        wanted = {c.sha256: c for c in chunks}
        have = remote.get(aid, {})
        new = [(slug, c) for sha, c in wanted.items() if sha not in have]
        stale = [d for sha, docs in have.items() if sha not in wanted for d in docs]
        dupes = [d for sha, docs in have.items() if sha in wanted for d in docs[1:]]
        delta.uploads += new
        delta.deletes += stale + dupes
        if not have:
            delta.status[aid] = "added"
        elif new or stale or dupes:
            delta.status[aid] = "updated"
        else:
            delta.status[aid] = "skipped"

    for aid, have in remote.items():
        if aid in local:
            continue
        if aid and aid in live_ids:
            delta.status[aid] = "kept"  # still published, just not scraped this run
            continue
        delta.deletes += [d for docs in have.values() for d in docs]
        delta.status[aid or "<no-id>"] = "deleted"
    return delta


def apply_delta(client, store_name: str, delta: Delta, workers: int = 8) -> dict:
    from kb.gemini_store import (  # keeps plan_delta importable without the SDK
        delete_documents,
        upload_chunks,
    )

    # Upload first, then delete: if the run dies halfway, the store has duplicates (fixed next run), never gaps.
    upload_failed = upload_chunks(client, store_name, delta.uploads, workers=workers) if delta.uploads else 0
    delete_failed = delete_documents(client, delta.deletes, workers=workers) if delta.deletes else 0
    return {
        "chunks_uploaded": len(delta.uploads) - upload_failed,
        "chunks_deleted": len(delta.deletes) - delete_failed,
        "failed": upload_failed + delete_failed,
    }
