"""Thin wrapper over Gemini File Search: one store document per pre-built chunk."""
from __future__ import annotations

import logging
import os
import random
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from google import genai
from google.genai import errors, types

from scraper.chunk import Chunk

log = logging.getLogger(__name__)

STORE_DISPLAY_NAME = os.getenv("GEMINI_STORE_NAME", "optibot-kb")
EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL") or "models/gemini-embedding-2"
# Our chunks are <= ~330 words, so with a 512 ceiling and no overlap each document stays exactly one chunk.
CHUNKING = types.ChunkingConfig(white_space_config=types.WhiteSpaceConfig(max_tokens_per_chunk=512, max_overlap_tokens=0))


for _noisy in ("httpx", "httpx2", "httpcore", "google_genai"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


def make_client(sdk_retry_attempts: int | None = None) -> genai.Client:
    """API key from API_KEY (as in `docker run -e API_KEY=...`) or GEMINI_API_KEY."""
    key = os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key:
        raise SystemExit("Set API_KEY or GEMINI_API_KEY (copy .env.sample to .env and fill it in).")
    http_options = None
    if sdk_retry_attempts is not None:
        http_options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=sdk_retry_attempts))
    return genai.Client(api_key=key, http_options=http_options)


def _retry(fn, *args, attempts: int = 6, **kwargs):
    """Retry transient API errors (429 / 5xx) with exponential backoff + jitter."""
    for i in range(attempts):
        try:
            return fn(*args, **kwargs)
        except errors.APIError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == attempts - 1:
                raise
            delay = min(2 ** i, 30) + random.random()
            log.warning("API %s, retry %d in %.1fs", e.code, i + 1, delay)
            time.sleep(delay)


def get_or_create_store(client: genai.Client) -> types.FileSearchStore:
    for store in client.file_search_stores.list():
        if store.display_name == STORE_DISPLAY_NAME:
            return store
    config = {"display_name": STORE_DISPLAY_NAME}
    if EMBEDDING_MODEL:
        config["embedding_model"] = EMBEDDING_MODEL
    store = _retry(client.file_search_stores.create, config=config)
    log.info("created store %s (%s)", store.name, STORE_DISPLAY_NAME)
    return store


def _meta(doc: types.Document) -> dict:
    out = {}
    for m in doc.custom_metadata or []:
        out[m.key] = m.string_value if m.string_value is not None else m.numeric_value
    return out


def remote_index(client: genai.Client, store_name: str) -> dict[str, dict[str, list[str]]]:
    """{article_id: {chunk_sha: [document names]}}. Docs without chunk_sha (legacy) get sha ''."""
    index: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for doc in client.file_search_stores.documents.list(parent=store_name, config={"page_size": 20}):
        meta = _meta(doc)
        index[str(meta.get("article_id", ""))][str(meta.get("chunk_sha", ""))].append(doc.name)
    return {aid: dict(shas) for aid, shas in index.items()}


def delete_documents(client: genai.Client, names: list[str], workers: int = 8) -> int:
    """Delete documents in parallel; returns how many failed."""
    def one(name: str) -> None:
        _retry(client.file_search_stores.documents.delete, name=name, config={"force": True})

    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fut, name in [(pool.submit(one, n), n) for n in names]:
            try:
                fut.result()
            except Exception:
                failed += 1
                log.exception("delete failed %s", name)
    return failed


def _start_upload(client: genai.Client, store_name: str, chunk: Chunk, slug: str):
    """Send one chunk; returns the long-running indexing operation without waiting for it."""
    metadata = [
        types.CustomMetadata(key="article_id", string_value=str(chunk.article_id)),
        types.CustomMetadata(key="chunk_sha", string_value=chunk.sha256),
        types.CustomMetadata(key="url", string_value=chunk.url),
        types.CustomMetadata(key="title", string_value=chunk.title[:250]),
        types.CustomMetadata(key="section", string_value=chunk.section[:250]),
        types.CustomMetadata(key="chunk_index", numeric_value=chunk.index),
    ]
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(chunk.text)
        path = fh.name
    try:
        return _retry(
            client.file_search_stores.upload_to_file_search_store,
            file=path,
            file_search_store_name=store_name,
            config=types.UploadToFileSearchStoreConfig(
                display_name=f"{slug}#{chunk.index}",
                mime_type="text/plain",
                custom_metadata=metadata,
                chunking_config=CHUNKING,
            ),
        )
    finally:
        os.unlink(path)


def upload_chunks(client: genai.Client, store_name: str, items: list[tuple[str, Chunk]],
                  workers: int = 8, poll_seconds: float = 3.0) -> int:
    """Phase 1: send all chunks in parallel. Phase 2: poll every pending operation in one loop.
    Returns how many chunks failed."""
    failed = 0
    pending: dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_start_upload, client, store_name, c, slug): f"{slug}#{c.index}" for slug, c in items}
        for fut in as_completed(futures):
            try:
                pending[futures[fut]] = fut.result()
            except Exception:
                failed += 1
                log.exception("upload failed %s", futures[fut])
    log.info("sent %d chunks, waiting for indexing", len(pending))

    while pending:
        def check(label_op):
            label, op = label_op
            return label, (op if op.done else _retry(client.operations.get, op))

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(check, pending.items()))
        for label, op in results:
            if not op.done:
                pending[label] = op
                continue
            del pending[label]
            if op.error:
                failed += 1
                log.error("indexing failed %s: %s", label, op.error)
        if pending:
            time.sleep(poll_seconds)
    return failed
