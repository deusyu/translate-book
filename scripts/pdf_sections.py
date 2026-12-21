"""Recognize short, bounded sections in Calibre's reflowed PDF HTML.

Calibre can leave a page heading as an ordinary paragraph, sometimes with
its first sentence on the same line. Inspect block anchors before Pandoc
discards them. They delimit candidates, not a physical page-number API.
"""
import re

import markdown_sections
from markdown_sections import heading_key
from sections import CHAPTER_START, HtmlBook, mark_html


RULES_VERSION = 1
_HEADING = re.compile(r"h[1-6]")
_ANCHOR = re.compile(r"(?:calibre_link-|page_)\d+")
_COVER = re.compile(r"images/[\w.-]+\.(?:jpe?g|png|gif|webp)", re.I)
_NON_TEXT = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|<img\b[^>]*>|<!--.*?-->", re.I | re.S)


def _require_text(text):
    if not any(c.isalpha() for c in text):
        raise ValueError("No readable PDF text. Try a PDF parser with OCR or supply extracted Markdown.")


def _boundary(el):
    return _HEADING.fullmatch(el.tag) or (el.tag == "p" and _ANCHOR.fullmatch(el.attrs.get("id") or ""))


def _groups(book):
    """Stay at body level. Never select a heading inside a table or aside."""
    body = next((el for el in book.root.descendants() if el.tag == "body"), book.root)
    _require_text(body.text())
    blocks = body.children
    while len(blocks) == 1 and not isinstance(blocks[0], str) and blocks[0].tag == "div":
        blocks = blocks[0].children
    if any(isinstance(block, str) for block in blocks):
        return
    group = []
    for block in blocks:
        anchor = block.attrs.get("id") or ""
        # Even an empty page anchor or page-break div must stop the range.
        if _boundary(block) or block.tag == "div":
            if anchor and book.ids[anchor] != block.start:
                raise ValueError("Ambiguous PDF section boundary")
            if group:
                yield group
            group = []
        if block.tag in ("p", "div") and not block.children:
            continue
        group.append(block)
    if group:
        yield group


def _label(head):
    """Return the category and any prose joined to a leading bold label."""
    text = head.text()
    category = markdown_sections.heading_category(text)
    if category or head.tag != "p" or not head.children:
        return category, ""
    first = head.children[0]
    while not isinstance(first, str) and first.tag == "span" and len(first.children) == 1:
        first = first.children[0]
    if not isinstance(first, str) and first.tag in ("b", "strong"):
        category = markdown_sections.heading_category(first.text())
        if category in ("copyright", "preface", "acknowledgments"):
            return category, text[len(first.text()):].strip()
    return "", ""


def _cover(group):
    if len(group) != 1 or group[0].tag != "p" or group[0].text():
        return None
    images = [el for el in group[0].descendants() if el.tag == "img"]
    if len(images) == 1 and _COVER.fullmatch(images[0].attrs.get("src") or ""):
        return images[0]
    return None


def _heading_style(el):
    """Calibre often encodes a heading as a single styled span inside a p."""
    if len(el.children) == 1 and not isinstance(el.children[0], str):
        child = el.children[0]
        if child.tag == "span":
            return child.attrs.get("class")


def _uncertain(group, *, entries=False):
    """Reject a range if reflow may have folded another page or chapter into it."""
    if not _boundary(group[0]) or any(el.tag != "p" for el in group[1:]):
        return True
    style = _heading_style(group[0])
    for el in group:
        prose = not entries and el is not group[0]
        if prose and style and _heading_style(el) == style:
            return True
        for child in el.descendants():
            if child.tag in ("br", "hr", "code") or _ANCHOR.fullmatch(child.attrs.get("id") or ""):
                return True
            if (prose and child.tag in ("b", "strong")
                    and (child.text() == el.text() or CHAPTER_START.match(child.text()))):
                return True
    return any(el.text().isdigit() for el in group[:-1])


def _title(group, metadata):
    if _uncertain(group):
        return False
    lines = [el.text() for el in group]
    if any(CHAPTER_START.match(line) for line in lines):
        return False
    if markdown_sections.heading_category(lines[0]) == "titlepage":
        return len(lines) > 1
    title = heading_key(metadata.get("title", ""))
    author = heading_key(metadata.get("creator", ""))
    if not title or markdown_sections.heading_category(lines[0]):
        return False
    text = heading_key(" ".join(lines))
    return text == title or (author not in ("", "unknown") and text in (title + author, title + "by" + author))


def _entries(blocks, category, targets):
    """Validate printed entries or whole-entry links before Calibre IDs disappear."""
    items = []
    for block in blocks:
        if block.tag != "p":
            return False
        text = block.text()
        links = [el for el in block.descendants() if el.tag == "a" and el.attrs.get("href")]
        if links:
            if len(links) != 1 or links[0].text() != text:
                return False
            text = f"[{text}]({links[0].attrs['href']})"
        items.append(text.replace("⋯", "…"))
    return markdown_sections.valid_entries("\n".join(items), category, blocks[0].start, targets)


def parser_regions(text, categories, title, assets):
    """Parser output can flatten a chapter into a bold line under a preface."""
    _require_text(_NON_TEXT.sub("", text))
    spans = markdown_sections.regions(text, categories, title=title, images=assets)
    for start, end, category, reason in spans:
        if category in ("titlepage", "copyright", "preface", "acknowledgments"):
            lines = [line.strip() for line in text[start:end].splitlines() if line.strip()]
            if (any(line.isdigit() for line in lines[:-1])
                    or any(CHAPTER_START.match(line.lstrip("*_ ")) or re.search(r"<br\b", line, re.I)
                           or re.fullmatch(r"(\*\*|__).+\1", line)
                           for line in lines[1:])):
                continue
        yield start, end, category, reason


def annotate(html, categories, metadata):
    book = HtmlBook(html, "PDF")
    groups = list(_groups(book))
    if not groups:
        return html, None
    targets = {g[0].attrs["id"]: g[0].start for g in groups if g[0].attrs.get("id")}
    cover = _cover(groups[0])
    opening = int(cover is not None)
    title = opening + 1 < len(groups) and _title(groups[opening], metadata)
    regions = []
    has_body = False
    for i, group in enumerate(groups):
        head = group[0]
        following = groups[i + 1][0] if i + 1 < len(groups) else None
        category, inline = _label(head)
        reason = "PDF heading and bounded section"
        if i == 0 and cover is not None:
            alt = heading_key(cover.attrs.get("alt") or "")
            if alt not in ("cover", "封面") and (alt or not title or not _boundary(head)):
                continue
            category, reason = "cover", "PDF opening image"
        elif i == opening and title:
            category, reason = "titlepage", "PDF opening title and credits"
        elif category == "titlepage":
            continue
        elif not category:
            has_body |= bool(head.text() and len(group) > 1)
            continue
        else:
            if _uncertain(group, entries=category in ("contents", "index")):
                continue
            if following is None and not (has_body and category in ("index", "acknowledgments")):
                continue
            if (following and _HEADING.fullmatch(head.tag) and _HEADING.fullmatch(following.tag)
                    and following.tag > head.tag):
                continue
            # Ignore one trailing folio as evidence, but keep it in the output.
            body = group[1:]
            if body and body[-1].text().isdigit():
                body = body[:-1]
            if not (inline or body):
                continue
            if category in ("index", "contents"):
                if not _entries(body, category, targets):
                    continue
            elif CHAPTER_START.match(inline) or any(CHAPTER_START.match(el.text()) for el in body):
                continue
        if category in categories:
            regions.append((head.start, group[-1].end, category, reason))
    return mark_html(html, regions, "PDF")
