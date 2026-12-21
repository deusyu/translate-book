"""Find complete sections in imported Markdown without rewriting the source.

Use offsets in the text that will actually be split, after YAML extraction,
image localization and formula normalization. No HTML round trip is needed.
"""
from collections import Counter
import re
from typing import NamedTuple
import unicodedata

from bilingual import INSIDE, START, Scanner
from sections import CHAPTER_START, HEADING_LABELS


RULES_VERSION = 2
_ATX = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*$")
_UNDERLINE = re.compile(r"(=+|-+)[ \t]*$")
_ATTRS = re.compile(r"\s*\{([^{}]+)\}\s*$")
_ID = re.compile(r"(?:\.[\w-]+\s+)*#([\w.:-]+)(?:\s+\.[\w-]+)*")
_NOTE = re.compile(r"^ {0,3}\[\^[^\]\s]+\]:", re.M)
_UNCERTAIN = re.compile(r"\s+#{1,6}\s|\s*(?:</?(?:h[1-6]|article|section|div)(?:\s|>)|:{3,})", re.I)
_COVER = re.compile(r'!\[([^\]\n]*)\]\(images/([^/\s()]+)(?:[ \t]+"[^"]*")?\)[ \t]*')
_LIST = re.compile(r"(?:[-+*]|\d+[.)])[ \t]+")
_LINK = re.compile(r"\[[^\]\n]+\]\(#([^\s()]+)\)")
# Match the end of a dot leader, never an isolated dot or space (3.2, Chapter 3).
# An ASCII comma between digits can be part of a number (1,000).
_PAGE = re.compile(r"(?:[\t，…]|\.\.|··|(?<!\d),|,\s)[^\S\t]*\d+(?:\s*[-–]\s*\d+)?$")
_NAMES = {name: category for category, names in HEADING_LABELS.items() for name in names}
_NAMES.update(dict.fromkeys(("titlepage", "扉页", "扉頁", "书名页", "書名頁"), "titlepage"))


class _Heading(NamedTuple):
    start: int
    end: int
    level: int
    label: str
    category: str
    anchor: str


def heading_key(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def heading_category(label):
    return _NAMES.get(heading_key(label), "")


def _headings(lines, kinds):
    offset = 0
    math = False
    for i, line in enumerate(lines):
        start = offset
        offset += len(line) + 1
        if kinds[i] == INSIDE:
            continue
        if math:
            if not line.strip() or line.rstrip().endswith("$$"):
                math = False
            continue
        if line.startswith("$$"):
            math = not line[2:].rstrip().endswith("$$")
            continue
        match = _ATX.match(line)
        if match:
            level = len(match[1])
            label = re.sub(r"\s+#+$", "", match[2])
            end = offset - 1
        elif (line.strip() and i + 1 < len(lines) and _UNDERLINE.fullmatch(lines[i + 1].lstrip())
              and not line.startswith((">", "<", "!", "#"))):
            # Even a numbered or linked Setext heading can start a chapter.
            # An indented one can stop a range but never opens a selection.
            level = 1 if lines[i + 1].lstrip()[0] == "=" else 2
            label = line
            end = offset + len(lines[i + 1])
        else:
            continue
        attrs = _ATTRS.search(label)
        # A second id or a hash inside a quoted attribute is not a target.
        anchor = _ID.fullmatch(attrs[1].strip()) if attrs else None
        if attrs and not anchor and not re.fullmatch(r"(?:\.[\w-]+\s*)+|-", attrs[1].strip()):
            attrs = None
        label = heading_key(label[:attrs.start()] if attrs else label)
        # A heading-like line in a paragraph may stop a range, but cannot
        # start one or provide a reliable link target.
        category = _NAMES.get(label, "") if kinds[i] == START else ""
        yield _Heading(start, end, level, label, category, anchor[1] if anchor and kinds[i] == START else "")


def valid_entries(body, category, start, anchors):
    """Only accept lists of entries, never the paragraphs of a chapter.

    Translated headings can lose their implicit slugs. A printed link needs
    a unique explicit target that will still exist in the translated book.
    """
    labels = set()
    targets = set()
    for line in body.splitlines():
        item = line.strip()
        if not item:
            continue
        bullet = _LIST.match(item)
        item = item[bullet.end():] if bullet else item
        link = _LINK.fullmatch(item)
        if link:
            target = anchors.get(link[1])
            if target is None or (category == "contents" and (target <= start or link[1] in targets)):
                return False
            targets.add(link[1])
        elif "[" in item or not (_PAGE.search(item) or category == "contents" and bullet):
            return False
        else:
            labels.add(item)
    if category == "index":
        return bool(labels or targets)
    return not (labels and targets) and len(labels or targets) >= 3


def blocks(text, parse):
    """Keep literal containers intact even when they contain apparent headings.

    The common splitter handles ordinary text and notes. The bilingual
    scanner also understands nested divs, HTML, tildes and long code fences.
    """
    lines = text.split("\n")
    kinds = Scanner().scan(text)
    start = i = 0
    while i + 1 < len(lines):
        if kinds[i] != START or kinds[i + 1] != INSIDE:
            i += 1
            continue
        if start < i:
            yield from parse("\n".join(lines[start:i]))
        start = i
        i += 1
        while i < len(lines) and kinds[i] == INSIDE:
            i += 1
        yield "\n".join(lines[start:i]), "container"
        start = i
    if start < len(lines):
        yield from parse("\n".join(lines[start:]))


def regions(text, categories, *, title="", images=(), entry_check=valid_entries):
    """Return nonoverlapping (start, end, category, reason) spans in book order."""
    selected = set(categories)
    found = []
    lines = text.split("\n")
    kinds = Scanner().scan(text)
    line = next((i for i, value in enumerate(lines) if value.strip()), None)
    if line is None:
        return []
    first = len(text) - len(text.lstrip())
    picture = _COVER.fullmatch(lines[line])
    if (picture and picture[2] in images and (line + 1 == len(lines) or not lines[line + 1].strip())
            and (heading_key(picture[1]) in ("cover", "封面") or heading_key(picture[2].rsplit(".", 1)[0]) in ("cover", "封面"))):
        end = first + len(lines[line])
        if "cover" in selected:
            found.append((first, end, "cover", "Markdown opening cover image"))
        first = len(text) - len(text[end:].lstrip())

    heads = list(_headings(lines, kinds))
    if not heads:
        return found
    counts = Counter(h.anchor for h in heads if h.anchor)
    anchors = {h.anchor: h.start for h in heads if counts[h.anchor] == 1}
    level = min(h.level for h in heads)
    opening = heads[0]
    if opening.start == first and opening.level == 1 and not CHAPTER_START.match(text[first:opening.end].lstrip("# ")):
        # The importer's fallback title is the first H1 itself. Only a title
        # supplied independently in the front matter corroborates that H1.
        if title and opening.label == heading_key(title) and not opening.category and "titlepage" in selected:
            found.append((opening.start, opening.end, "titlepage", "Markdown heading matches YAML title"))
        if (not opening.category and len(heads) > 1 and all(h.level >= 2 for h in heads[1:])
                and (opening.label == heading_key(title) or not text[opening.end:heads[1].start].strip())):
            level = 2

    has_body = False
    for i, head in enumerate(heads):
        if head.level != level:
            continue
        following = heads[i + 1] if i + 1 < len(heads) else None
        end = following.start if following else len(text)
        body = text[head.end:end].strip("\n")
        category = head.category
        if not category:
            if head.start != first or head.label != heading_key(title):
                has_body |= bool(body.strip())
            continue
        if category not in selected or not body.strip() or _NOTE.search(body):
            continue
        if category == "titlepage" and head.start != first:
            continue
        if following:
            if following.level > level:
                continue  # A nested heading could be the start of the body.
        elif not has_body or category not in ("index", "acknowledgments"):
            continue
        if category in ("contents", "index"):
            if not entry_check(body, category, head.start, anchors):
                continue
        elif any(CHAPTER_START.match(line.lstrip()) or _UNCERTAIN.match(line) for line in body.splitlines()):
            continue
        found.append((head.start, end, category, "Markdown heading and bounded section"))
    return found
