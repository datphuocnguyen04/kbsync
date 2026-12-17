"""Render articles to Markdown files and maintain a manifest for change detection."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from slugify import slugify as _slugify

from .convert import html_to_markdown

MANIFEST_NAME = "_manifest.json"


def slugify(title: str) -> str:
    return _slugify(title, max_length=80, word_boundary=True) or "article"


def render_article(article: dict) -> str:
    front = {
        "title": article["title"].strip(),
        "article_id": article["id"],
        "url": article["html_url"],
        "section_id": article.get("section_id"),
        "updated_at": article.get("updated_at"),
        "labels": sorted(article.get("label_names") or []),
    }
    header = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=1000, default_flow_style=None)
    body = html_to_markdown(article["body"])
    return (
        f"---\n{header}---\n\n"
        f"# {front['title']}\n\n"
        f"Article URL: {front['url']}\n\n"
        f"{body}"
    )


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_manifest(out_dir: Path) -> dict:
    path = out_dir / MANIFEST_NAME
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_manifest(out_dir: Path, manifest: dict) -> None:
    ordered = dict(sorted(manifest.items(), key=lambda kv: kv[1]["file"]))
    (out_dir / MANIFEST_NAME).write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def assign_filename(article: dict, manifest: dict, taken: set[str]) -> str:
    """Stable file name: reuse the one recorded for this id, else slug (+id on collision)."""
    key = str(article["id"])
    if key in manifest:
        name = manifest[key]["file"]
    else:
        name = f"{slugify(article['title'])}.md"
        if name in taken:
            name = f"{slugify(article['title'])}-{article['id']}.md"
    taken.add(name)
    return name
