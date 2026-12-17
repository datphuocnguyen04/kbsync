"""Daily job: re-scrape the help center, then upload only the delta to the Gemini File Search store.

Usage:
  python main.py                      # all articles
  python main.py --limit 35 --include-query youtube
  python main.py --no-upload          # scrape + convert only
Env: API_KEY (or GEMINI_API_KEY); optional LAST_RUN_S3_URI=s3://bucket/key.json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from scraper.pipeline import scrape

log = logging.getLogger("main")


def publish_last_run(summary: dict, path: Path) -> None:
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    uri = os.getenv("LAST_RUN_S3_URI")
    if uri:
        import boto3  # only needed in the cloud job

        bucket, _, key = uri.removeprefix("s3://").partition("/")
        boto3.client("s3").put_object(Bucket=bucket, Key=key, Body=path.read_bytes(), ContentType="application/json")
        log.info("last run artefact -> %s", uri)


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=None, help="only the N most recently updated articles (dev)")
    parser.add_argument("--include-query", action="append", default=[], metavar="TEXT",
                        help="also include the best search match for TEXT (repeatable)")
    parser.add_argument("--out", type=Path, default=Path("articles"))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--no-upload", action="store_true")
    parser.add_argument("--last-run", type=Path, default=Path("last_run.json"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    scraped = scrape(args.out, args.limit, args.include_query)
    summary = {
        "started_at": started.isoformat(timespec="seconds"),
        "articles": len(scraped.local),
        "chunks": scraped.chunk_count,
        "scrape_failed": scraped.failed,
    }

    if not args.no_upload:
        from kb.gemini_store import get_or_create_store, make_client, remote_index
        from kb.sync import apply_delta, plan_delta

        client = make_client()
        store = get_or_create_store(client)
        remote = remote_index(client, store.name)
        delta = plan_delta(scraped.local, remote, scraped.live_ids)
        for aid, state in sorted(delta.status.items()):
            if state in ("added", "updated", "deleted"):
                log.info("%s %s", state, scraped.local.get(aid, (aid,))[0])
        applied = apply_delta(client, store.name, delta, workers=args.workers)
        store = client.file_search_stores.get(name=store.name)
        summary.update({
            "added": delta.count("added"),
            "updated": delta.count("updated"),
            "skipped": delta.count("skipped"),
            "deleted": delta.count("deleted"),
            **applied,
            "store_active_documents": store.active_documents_count,
        })

    summary["failed"] = summary.get("failed", 0) + scraped.failed
    summary["duration_s"] = round(time.monotonic() - t0, 1)
    summary["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    log.info("SUMMARY " + " ".join(f"{k}={v}" for k, v in summary.items() if not k.endswith("_at")))
    publish_last_run(summary, args.last_run)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
