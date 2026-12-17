"""Convert Zendesk article HTML into clean, GitHub-flavoured Markdown."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from markdownify import MarkdownConverter

from .fetch import BASE_URL

# Attributes worth keeping; everything else (style, id, data-*, class...) is noise.
KEEP_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt"}, "code": {"class"}, "pre": {"class"}}
DROP_TAGS = ["script", "style", "noscript", "form", "button", "svg"]
HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
INLINE = ["strong", "b", "em", "i"]
# Author-written navigation / promo blocks to drop ("Remove nav/ads").
NAV_SECTIONS = re.compile(r"^\s*related articles?\s*:?\s*$", re.IGNORECASE)
PROMO_LINE = re.compile(r"OptiSigns is the leader in \[digital signage software\]\([^)]*\)\.?[ \t]*")
FENCE = re.compile(r"(^```[^\n]*\n.*?^```[ \t]*$)", re.MULTILINE | re.DOTALL)


def _code_language(el: Tag) -> str:
    for node in (el, el.find("code")):
        if isinstance(node, Tag):
            for cls in node.get("class", []):
                m = re.match(r"(?:language|lang)-(\w+)", cls)
                if m and m.group(1).lower() not in {"auto", "none", "plaintext", "text"}:
                    return m.group(1)
    return ""


def _github_slug(text: str) -> str:
    """GitHub's heading-anchor algorithm (without the duplicate suffix)."""
    text = text.replace("\xa0", " ").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def _in_code(node) -> bool:
    return any(p.name in ("pre", "code") for p in node.parents)


class _Converter(MarkdownConverter):
    def convert_img(self, el, text, parent_tags):
        alt = (el.get("alt") or "").strip() or "image"
        src = el.get("src") or ""
        return f"![{alt}]({src})" if src else ""


def _normalize_text(soup: BeautifulSoup) -> None:
    """NBSP/zero-width cleanup and '<' escaping, done before markdownify so spacing at tag edges survives."""
    for s in list(soup.find_all(string=True)):
        if isinstance(s, Comment) or _in_code(s):
            continue
        new = s.replace("\xa0", " ").replace("\u200b", "").replace("<", "\\<")
        if new != s:
            s.replace_with(NavigableString(new))


def _drop_nav_sections(soup: BeautifulSoup) -> None:
    for h in list(soup.find_all(HEADINGS)):
        if h.parent is None or not NAV_SECTIONS.match(h.get_text(" ", strip=True)):
            continue
        # The section is only a link list: stop at the next heading of any level.
        node = h.next_sibling
        while node is not None:
            nxt = node.next_sibling
            if isinstance(node, Tag) and node.name in HEADINGS:
                break
            node.extract()
            node = nxt
        h.decompose()


def _merge_adjacent_bold(soup: BeautifulSoup) -> None:
    """<strong>A</strong> <strong>B</strong> -> <strong>A B</strong> (avoids '**A** **B**' / '**AB**')."""
    for s in soup.find_all(["strong", "b"]):
        if s.decomposed:
            continue
        while True:
            nxt, ws = s.next_sibling, None
            if isinstance(nxt, NavigableString) and not nxt.strip():
                ws, nxt = nxt, nxt.next_sibling
            if not (isinstance(nxt, Tag) and nxt.name in ("strong", "b")):
                break
            if ws is not None:
                s.append(" ")
                ws.extract()
            for child in list(nxt.contents):
                s.append(child)
            nxt.decompose()


def _fix_tables(soup: BeautifulSoup) -> None:
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        # Single-column "tables" are styled NOTE/TIP callouts -> blockquotes.
        if rows and all(len(r.find_all(["td", "th"], recursive=False)) <= 1 for r in rows):
            quote = soup.new_tag("blockquote")
            cells = [c for r in rows for c in r.find_all(["td", "th"], recursive=False)]
            for i, cell in enumerate(cells):
                label = cell.get_text(" ", strip=True)
                if i == 0 and len(cells) > 1 and len(label) <= 20 and label.upper() == label:
                    strong = soup.new_tag("strong")
                    strong.string = label.rstrip(":") + ":"
                    para = soup.new_tag("p")
                    para.append(strong)
                    quote.append(para)
                    continue
                for child in list(cell.contents):
                    quote.append(child)
            table.replace_with(quote)
            continue

        # GFM has no merged cells: expand colspan into empty cells, then pad every row to the same width.
        for cell in table.find_all(["td", "th"]):
            span = int(cell.attrs.pop("colspan", 1) or 1)
            cell.attrs.pop("rowspan", None)
            for _ in range(max(span, 1) - 1):
                cell.insert_after(soup.new_tag(cell.name))
            # Block content inside a cell would break the row.
            for block in cell.find_all(["p", "li"]):
                block.insert_after(" ")
                block.unwrap()
            for lst in cell.find_all(["ul", "ol"]):
                lst.unwrap()
        width = max(len(r.find_all(["td", "th"], recursive=False)) for r in rows) if rows else 0
        for r in rows:
            cells = r.find_all(["td", "th"], recursive=False)
            for _ in range(width - len(cells)):
                r.append(soup.new_tag(cells[-1].name if cells else "td"))


def _clean(soup: BeautifulSoup) -> None:
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()

    # Embedded videos -> plain link so the content isn't silently lost.
    for frame in soup.find_all(["iframe", "video"]):
        src = frame.get("src")
        if not src and frame.name == "video" and frame.find("source"):
            src = frame.find("source").get("src")
        if src:
            src = urljoin("https://", src) if src.startswith("//") else urljoin(BASE_URL + "/", src)
            a = soup.new_tag("a", href=src)
            a.string = f"Embedded video: {src}"
            p = soup.new_tag("p")
            p.append(a)
            frame.replace_with(p)
        else:
            frame.decompose()

    for tag in soup.find_all(["span", "font", "div", "section", "article", "u"]):
        tag.unwrap()

    _drop_nav_sections(soup)

    # One H1 per file (the title): push body headings down a level if needed.
    if soup.find("h1"):
        for h in soup.find_all(HEADINGS):
            h.name = f"h{min(int(h.name[1]) + 1, 6)}"

    # Headings: no bold inside; image-only "headings" become paragraphs.
    for h in soup.find_all(HEADINGS):
        for b in h.find_all(["strong", "b"]):
            b.unwrap()
        if not h.get_text(strip=True):
            h.name = "p"

    # Zendesk anchors (<a name="X"> / id="X") -> GitHub heading slugs (with -1, -2 for duplicates).
    seen: dict[str, int] = {}
    slug_of: dict[int, str] = {}
    for h in soup.find_all(HEADINGS):
        base = _github_slug(h.get_text(" ", strip=True))
        n = seen.get(base, 0)
        seen[base] = n + 1
        slug_of[id(h)] = base if n == 0 else f"{base}-{n}"
    anchor_map = {}
    for el in soup.find_all(lambda t: (t.name == "a" and t.get("name")) or (t.name in HEADINGS and t.get("id"))):
        if el.name in HEADINGS:
            heading = el
        else:
            heading = el.find_parent(HEADINGS) or el.find_next(HEADINGS)
        if heading is not None and id(heading) in slug_of:
            anchor_map[el.get("name") or el.get("id")] = slug_of[id(heading)]
    for a in soup.find_all("a", href=True):
        if a["href"].startswith("#") and a["href"][1:] in anchor_map:
            a["href"] = "#" + anchor_map[a["href"][1:]]

    # <a name="X"></a> anchor stubs carry no content.
    for a in soup.find_all("a"):
        if not a.get("href"):
            a.unwrap() if a.get_text(strip=True) else a.decompose()

    # Absolute URLs work on GitHub and inside a vector store; keep in-page #anchors.
    for tag, attr in (("a", "href"), ("img", "src")):
        for el in soup.find_all(tag):
            val = (el.get(attr) or "").strip()
            if val and not val.startswith("#"):
                el[attr] = urljoin(BASE_URL + "/", val)

    _fix_tables(soup)

    for el in soup.find_all(True):
        keep = KEEP_ATTRS.get(el.name, set())
        el.attrs = {k: v for k, v in el.attrs.items() if k in keep}

    _normalize_text(soup)

    # Whitespace-only inline tags keep their space; empty paragraphs go.
    for el in soup.find_all(INLINE):
        if not el.get_text(strip=True) and not el.find("img"):
            el.replace_with(" " if el.get_text() else "")
    _merge_adjacent_bold(soup)
    for p in soup.find_all("p"):
        if not p.get_text(strip=True) and not p.find("img"):
            p.decompose()


def _tidy(text: str) -> str:
    """Whitespace cleanup for prose segments only (never inside fenced code)."""
    text = PROMO_LINE.sub("", text)
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)        # trailing spaces
    text = re.sub(r"(\S)[ ]{2,}(\S)", r"\1 \2", text)        # double spaces mid-line
    text = re.sub(r"^ (?=[^\s\-*+\d>|])", "", text, flags=re.MULTILINE)  # stray single leading space
    return re.sub(r"\n{3,}", "\n\n", text)                  # blank-line runs


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    _clean(soup)
    md = _Converter(
        heading_style="ATX",
        bullets="-",
        strong_em_symbol="*",
        escape_underscores=False,
        escape_misc=False,
        table_infer_header=True,
        code_language_callback=_code_language,
    ).convert_soup(soup)

    parts = FENCE.split(md)
    md = "".join(p if i % 2 else _tidy(p) for i, p in enumerate(parts))
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = re.sub(r"(?:\n\s*---\s*)+$", "", md.rstrip())   # dangling horizontal rules at the end
    return md.strip() + "\n"
