"""Split article Markdown into heading-aware, self-contained chunks for a vector store.

Strategy (see README):
- Split at `##` sections; a section over MAX_WORDS is split again at `###`, then by paragraph,
  carrying one short paragraph of overlap. Code fences and tables are never cut mid-way
  (an oversize one is split by lines and its fence / table header is repeated).
- Sections under MIN_WORDS are merged into the next one.
- Every chunk starts with "# Title — Section" and "Article URL: ..." so any retrieved chunk can be cited.
- MAX_WORDS stays well under Gemini File Search's 512-per-chunk ceiling, so one document = one chunk.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import yaml

MAX_WORDS = 300
MIN_WORDS = 60
OVERLAP_MAX_WORDS = 60

IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
NOISE_ALT = re.compile(r"^(image|mceclip\d*|.*\.(png|jpe?g|gif|webp))$", re.IGNORECASE)


@dataclass
class Chunk:
    article_id: int
    url: str
    title: str
    section: str
    index: int
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def words(self) -> int:
        return _words(self.text)


def _words(text: str) -> int:
    return len(text.split())


def split_front_matter(md: str) -> tuple[dict, str]:
    if not md.startswith("---\n"):
        return {}, md
    end = md.index("\n---\n", 4)
    return yaml.safe_load(md[4:end]) or {}, md[end + 5:]


def _image_alt(m: re.Match) -> str:
    alt = m.group(1).strip()
    return "" if not alt or NOISE_ALT.match(alt) else f"[Image: {alt}]"


def _blocks(body: str) -> list[str]:
    """Blank-line separated blocks; a fenced code block is always one block."""
    blocks, cur, in_fence = [], [], False
    for line in body.split("\n"):
        if line.startswith("```"):
            in_fence = not in_fence
        if not line.strip() and not in_fence:
            if cur:
                blocks.append("\n".join(cur))
                cur = []
            continue
        cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _split_oversize_block(block: str) -> list[str]:
    """Split a single huge table / code fence / paragraph by lines, keeping it valid Markdown."""
    lines = block.split("\n")
    head, tail, body = [], [], lines
    if lines[0].startswith("```"):
        head, tail, body = [lines[0]], ["```"], lines[1:-1]
    elif lines[0].startswith("|") and len(lines) > 2:
        head, body = lines[:2], lines[2:]
    budget = MAX_WORDS - _words("\n".join(head))
    pieces, cur = [], []
    for line in body:
        if cur and _words("\n".join(cur + [line])) > budget:
            pieces.append("\n".join(head + cur + tail))
            cur = []
        cur.append(line)
    if cur:
        pieces.append("\n".join(head + cur + tail))
    return pieces


def _pack(blocks: list[str]) -> list[str]:
    """Greedy-pack blocks into pieces <= MAX_WORDS with one short block of overlap."""
    flat: list[str] = []
    for b in blocks:
        flat.extend(_split_oversize_block(b) if _words(b) > MAX_WORDS else [b])
    pieces, cur = [], []
    for b in flat:
        if cur and _words("\n\n".join(cur + [b])) > MAX_WORDS:
            pieces.append("\n\n".join(cur))
            last = cur[-1]
            overlap = last if _words(last) <= OVERLAP_MAX_WORDS and not last.startswith(("#", "```", "|")) else None
            cur = [overlap] if overlap and _words(overlap) + _words(b) <= MAX_WORDS else []
        cur.append(b)
    if cur:
        pieces.append("\n\n".join(cur))
    return pieces


def _sections(blocks: list[str], level: str) -> list[tuple[str, list[str]]]:
    """Group blocks under headings of exactly `level` (e.g. '## '). Intro gets heading ''."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for b in blocks:
        if b.startswith(level) and "\n" not in b:
            out.append((b[len(level):].strip(), [b]))
        else:
            out[-1][1].append(b)
    return [(h, bs) for h, bs in out if bs]


def chunk_article(md: str) -> list[Chunk]:
    meta, body = split_front_matter(md)
    title, url, article_id = meta["title"], meta["url"], int(meta["article_id"])

    # Drop the H1 + Article URL lines (re-added per chunk) and image URLs (noise for embeddings).
    body = re.sub(r"^# .*\n|^Article URL: .*\n", "", body, count=2, flags=re.MULTILINE)
    body = IMAGE.sub(_image_alt, body)
    blocks = [b for b in _blocks(body) if b.strip() and b.strip() != "---"]

    # 1) ## sections, 2) oversize -> ### subsections, 3) still oversize -> paragraph packing.
    units: list[tuple[str, str]] = []
    for heading, sec_blocks in _sections(blocks, "## "):
        if _words("\n\n".join(sec_blocks)) <= MAX_WORDS:
            units.append((heading, "\n\n".join(sec_blocks)))
            continue
        for sub_heading, sub_blocks in _sections(sec_blocks, "### "):
            label = " / ".join(x for x in (heading, sub_heading) if x)
            for piece in _pack(sub_blocks):
                units.append((label or heading, piece))

    # Merge tiny units into the next one (or the previous, for the last unit).
    merged: list[tuple[str, str]] = []
    pending: tuple[str, str] | None = None
    for heading, text in units:
        if pending:
            if _words(pending[1] + "\n\n" + text) <= MAX_WORDS:
                heading, text = pending[0] or heading, pending[1] + "\n\n" + text
            else:
                merged.append(pending)  # doesn't fit: keep the small unit on its own
            pending = None
        if _words(text) < MIN_WORDS:
            pending = (heading, text)
            continue
        merged.append((heading, text))
    if pending:
        if merged and _words(merged[-1][1] + pending[1]) <= MAX_WORDS:
            merged[-1] = (merged[-1][0], merged[-1][1] + "\n\n" + pending[1])
        else:
            merged.append(pending)

    chunks = []
    for i, (heading, text) in enumerate(merged):
        section = heading or "Overview"
        header = f"# {title} — {section}\nArticle URL: {url}\n\n"
        chunks.append(Chunk(article_id, url, title, section, i, header + text.strip() + "\n"))
    return chunks
