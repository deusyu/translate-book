"""Recognize short, bounded sections in Calibre's reflowed PDF HTML.

Calibre can leave a page heading as an ordinary paragraph, sometimes with
its first sentence on the same line. Inspect block anchors before Pandoc
discards them. They delimit candidates, not a physical page-number API.
"""
import re

import markdown_sections
from markdown_sections import heading_key
from sections import CHAPTER_START, HtmlBook, mark_html


RULES_VERSION = 5
_HEADING = re.compile(r"h[1-6]")
_ANCHOR = re.compile(r"(?:calibre_link-|page_)\d+")
_COVER = re.compile(r"images/[\w.-]+\.(?:jpe?g|png|gif|webp)", re.I)
_NON_TEXT = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|<img\b[^>]*>|<!--.*?-->", re.I | re.S)
_SECTION_START = re.compile(
    r"(?:introduction|prologue|epilogue|afterword|about the authors?|part\s+(?!of\b)\w+"
    r"|dedication|appendix|appendices|(?:a\s+)?note\s+on\s+the\s+text"
    r"|(?:translator|editor|author)['’]s\s+(?:preface|foreword))\b"
    # "Foreword by Lee" is a heading. "Foreword writers helped" is prose.
    r"|(?:preface|foreword)\b(?=\s*(?:$|[.:：?!—–-]|(?:by|to|for)\b|(?-i:[A-Z])))"
    r"|序(?=\s*(?:$|[。！？：]))"
    r"|第\s*[0-9０-９〇零一二三四五六七八九十百千万萬两兩]+\s*(?:回|节|節|卷|部|篇)"
    r"|(?:引言|导论|導論|绪论|緒論|楔子|序章|序幕|后记|後記|正文|尾声|尾聲|作者简介|作者簡介"
    r"|[献獻题題][辞辭词詞]|附[录錄]|(?:[译譯编編]者?|推[荐薦]|作者|原|自|代)序)",
    re.I,
)
_SENTENCE_END = re.compile(r"""[.?!。？！…]["'”’」』）)\]]*$""")
_SENTENCE_BREAK = re.compile(r"""(?:[。！？!?…⋯]|\.(?!\d))["'”’」』）)\]]*\s*""")
_PAUSE = re.compile(r"""[:;：；]["'”’」』）)\]]*\s*""")
_NUMBERED_CHAPTER = re.compile(
    r"chapter\s+(?:\d+|[ivxlcdm]+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty"
    r"|sixty|seventy|eighty|ninety)\b", re.I,
)
_PUBLICATION = re.compile(
    r"^(?:©|copyright\b|isbn\b|all rights reserved\b|(?:published|printed|translated|edited|written|by)\b"
    r"|版权所有|版權所有)|(?:\b(?:press|publishers?|edition|inc|ltd)|出版社)[.。]?$", re.I,
)
_EDITION_DATE = re.compile(
    r"(?:first\s+published|reprinted|[\w-]+\s+edition)(?:\s+in)?\s+\d{4}(?:\s*[,\-–]\s*\d{4})*\.?", re.I,
)
_COPYRIGHT_CREDIT = re.compile(
    r"(?:text|illustrations?)\s+(?:copyright\b\s*©?|©)\s*"
    r"(?:[^\W\d_]\.|[\w’'-]+)(?:\s+(?:[^\W\d_]\.|[\w’'-]+))*\.?", re.I,
)
_CATALOG = re.compile(r"(?:library of congress )?catalogu?ing[- ]in[- ]publication(?: data)?", re.I)
_CATALOG_FIELD = re.compile(
    r"names:\s*[^,]+,\s*[^,]+,\s*(?:author|editor|illustrator|translator)\.?"
    r"|title:\s*[^/\s][^/]*/\s+(?P<author>.+?)[.。]?", re.I,
)
_WEBSITE = re.compile(r"(?:https?://|www\.)\S+", re.I)
_WEBSITE_NOTICE = re.compile(r"(?:for more information,?\s+)?visit our website\.?", re.I)
_GENRE_CREDIT = re.compile(r"a\s+(?:novel|novella|memoir)(?:\s+by\s+(?P<author>.+))?[.。]", re.I)
_NAME_PART = re.compile(r"[^\W\d_](?:\.|[\w’'-]*)")
# A heading merged with the paragraph above (night.The Beginning), or
# with the start of the sentence below (The Beginning At dawn ...).
_JOINED_TITLE = re.compile(r"[a-z]{2}[.!?][A-Z]|^(?:[A-Z][a-z]*\s+){2}[A-Z]|^[IVXLCDM]+\s+[A-Z]")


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


def _valid_credit(match):
    """Check the optional author in a genre or catalog line, including initials."""
    if not match:
        return False
    if not match["author"]:
        return True
    words = match["author"].split()
    if not 1 <= len(words) <= 6 or not all(_NAME_PART.fullmatch(word) for word in words):
        return False
    # Short bylines need no capitalization. Avoid prose like "a novel by the sea".
    if all(word[0].isupper() for word in words):
        return True
    return len(words) <= 3 and words[0].casefold() not in ("a", "an", "the", "itself")


def _catalog_field(header, line):
    return _CATALOG.fullmatch(header) and _valid_credit(_CATALOG_FIELD.fullmatch(line))


def _imprint_pair(line, following):
    """Both lines must fit the same kind of publication record."""
    if _catalog_field(line, following):
        return True
    if _WEBSITE.fullmatch(line):
        return bool(_WEBSITE_NOTICE.fullmatch(following))
    return any(pattern.fullmatch(line) and pattern.fullmatch(following)
               for pattern in (_EDITION_DATE, _COPYRIGHT_CREDIT))


def _chapter_after_pause(line):
    """Require a chapter number after a colon or semicolon, unlike a sentence break."""
    for tail in _PAUSE.split(line)[1:]:
        if _NUMBERED_CHAPTER.match(tail) or (tail.startswith("第") and CHAPTER_START.match(tail)):
            return True
    return False


def _lost_boundary(lines, category, title=""):
    """When a heading loses its markup, translate the entire suspect range."""
    prose = category in ("preface", "acknowledgments")
    lines = [line for line in lines if line]
    for i, line in enumerate(lines):
        book_title = category == "titlepage" and i == 0 and heading_key(line) == heading_key(title)
        if not book_title and (markdown_sections.heading_category(line) or CHAPTER_START.match(line)
                               or _SECTION_START.match(line) or re.fullmatch(r"[IVXLCDM]+\.?", line)):
            return True
        # A PDF reader may join a heading to both its preceding sentence and
        # the following paragraph. Recheck each sentence, including after quotes.
        for tail in _SENTENCE_BREAK.split(line)[1:]:
            if CHAPTER_START.match(tail) or _SECTION_START.match(tail) or (prose and _JOINED_TITLE.match(tail)):
                return True
        # "Title: Chapter One / A. Lee." can itself be a catalog record.
        if _chapter_after_pause(line) and not (category == "copyright" and i and _catalog_field(lines[i - 1], line)):
            return True
        if prose:
            # A short line without punctuation can be a heading or signature.
            # Never keep a page ending mid-sentence, even after a long line.
            if (len(line) <= 72 or i == len(lines) - 1) and not _SENTENCE_END.search(line):
                return True
            if _JOINED_TITLE.search(line):
                return True
        elif i + 1 < len(lines) and len(line) <= 72 and not _SENTENCE_END.search(line):
            following = lines[i + 1]
            if not _SENTENCE_END.search(following) or _PUBLICATION.search(line) or _PUBLICATION.search(following):
                continue
            if category == "copyright" and _imprint_pair(line, following):
                continue
            # Even a confirmed title like "Dedication" can precede real prose.
            if (book_title and _valid_credit(_GENRE_CREDIT.fullmatch(following))
                    and all(s.isdigit() or _PUBLICATION.search(s) for s in lines[2:])):
                continue
            return True
    return False


def _title(group, metadata):
    if _uncertain(group):
        return False
    lines = [el.text() for el in group]
    if CHAPTER_START.match(lines[0]) or _lost_boundary(lines[1:], "titlepage", metadata.get("title", "")):
        return False
    if markdown_sections.heading_category(lines[0]) == "titlepage":
        return any(not line.isdigit() for line in lines[1:])
    title = heading_key(metadata.get("title", ""))
    author = heading_key(metadata.get("creator", ""))
    if not title or markdown_sections.heading_category(lines[0]):
        return False
    expected = {title}
    if author not in ("", "unknown"):
        expected.update((title + author, title + "by" + author))
    # Disregard one separate folio only for the comparison, never in the book.
    return (heading_key(" ".join(lines)) in expected
            or lines[-1].isdigit() and heading_key(" ".join(lines[:-1])) in expected)


def _printed_entries(body, category, start, targets):
    # Calibre can put a whole row of TeX dot leaders in one paragraph.
    # Split only after a strong leader and a page number in the validation
    # copy. A single dot, two spaced dots and spaces alone stay ambiguous.
    rows = []
    for line in body.splitlines():
        if "[" not in line:
            line = re.sub(r"\.(?:[^\S\n]*\.){2,}", "...", line.replace("⋯", "…"))
            line = re.sub(r"\.\.\. *(\d+(?: *[-–] *\d+)?) +(?=[^\s–-])", r"...\1\n", line)
            if any(part.lstrip().startswith("...") for part in line.splitlines()):
                return False
        rows.append(line)
    return markdown_sections.valid_entries("\n".join(rows), category, start, targets)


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
        items.append(text)
    return _printed_entries("\n".join(items), category, blocks[0].start, targets)


def parser_regions(text, categories, title, assets):
    """Parser output can flatten a chapter into a bold line under a preface."""
    _require_text(_NON_TEXT.sub("", text))
    spans = markdown_sections.regions(text, categories, title=title, images=assets, entry_check=_printed_entries)
    for start, end, category, reason in spans:
        if category in ("titlepage", "copyright", "preface", "acknowledgments"):
            lines = _NON_TEXT.sub("", text[start:end]).splitlines()[1:]
            if lines and re.fullmatch(r"\s*(?:=+|-+)\s*", lines[0]):  # Setext underline
                lines.pop(0)
            lines = [line.strip() for line in lines if line.strip()]
            if lines and lines[-1].isdigit():
                lines.pop()
            if any(line.isdigit() or re.search(r"<br\b", line, re.I)
                   or re.fullmatch(r"(\*\*|__).+\1", line) for line in lines):
                continue
            if _lost_boundary([line.strip("*_ ") for line in lines], category, title):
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
            elif _lost_boundary([inline] + [el.text() for el in body], category):
                continue
        if category in categories:
            regions.append((head.start, group[-1].end, category, reason))
    return mark_html(html, regions, "PDF")
