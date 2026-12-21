"""Recognize bounded sections among the direct children of a Word document body.

Read paragraph styles before conversion removes them. Return ranges in the
original XML, even when blank paragraphs and bookmarks separate the entries.
"""
import re
from typing import NamedTuple
import unicodedata


RULES_VERSION = 2
_IMAGE_REFS = {
    "{http://schemas.openxmlformats.org/drawingml/2006/main}blip": "embed",
    "{urn:schemas-microsoft-com:vml}imagedata": "id",
}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_CHAPTER = re.compile(r"chapter\s|第\s*[0-9０-９〇零一二三四五六七八九十百千万萬两兩]+\s*章", re.I)
_LABELS = {
    "preface": {"preface", "foreword", "前言", "序", "序言", "序文"},
    "acknowledgments": {"acknowledgments", "acknowledgements", "致谢", "致謝", "鸣谢", "鳴謝"},
    "copyright": {"copyright", "copyrightpage", "imprint", "版权", "版權", "版权页", "版權頁",
                  "版权声明", "版權聲明", "出版说明", "出版說明"},
    "contents": {"contents", "tableofcontents", "目录", "目錄", "目次"},
    "index": {"index", "索引"},
}
_STYLES = {
    "title": "title", "标题": "title", "標題": "title",
    "subtitle": "credit", "副标题": "credit", "副標題": "credit",
    "author": "credit", "作者": "credit", "date": "credit", "日期": "credit",
    "copyright": "copyright", "copyrightpage": "copyright", "版权": "copyright", "版權": "copyright",
    "tocheading": "toc_title", "目录标题": "toc_title", "目錄標題": "toc_title",
    "indexheading": "index_title", "索引标题": "index_title", "索引標題": "index_title",
}


def _key(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _role(name):
    key = _key(name)
    if re.fullmatch(r"(?:toc|目录|目錄)[1-9]", key):
        return "contents"
    if re.fullmatch(r"(?:index|索引)[1-9]", key):
        return "index"
    if re.fullmatch(r"(?:heading|标题|標題)[1-9]", key):
        return "heading" + key[-1]
    return _STYLES.get(key)


class _Block(NamedTuple):
    index: int
    role: str
    label: str
    page_before: bool
    section_before: bool


def _single_picture(node):
    images = [child for child in node.iter() if child.tag in _IMAGE_REFS]
    return len(images) == 1 and bool(images[0].get(_REL + _IMAGE_REFS[images[0].tag]))


class _Reader:
    def __init__(self, body, styles):
        w = self.w = body.tag[:-len("body")]
        self.styles = {}
        if styles is not None:
            for style in styles.findall(w + "style"):
                key = style.get(w + "styleId")
                if key and style.get(w + "type", "paragraph") == "paragraph":
                    self.styles[key] = style

    def value(self, node, child):
        el = node.find(self.w + child)
        return el.get(self.w + "val", "") if el is not None else ""

    def properties(self, p):
        """Use the nearest declaration for each property, including explicit off."""
        w = self.w
        role = outline = before = None
        seen = set()
        while p is not None:
            props = p.find(w + "pPr")
            if props is not None:
                outline = outline or self.value(props, "outlineLvl")
                br = props.find(w + "pageBreakBefore")
                if before is None and br is not None:
                    before = br.get(w + "val", "1") not in ("0", "false", "off")
            if p.tag == w + "p":
                key = self.value(props, "pStyle") if props is not None else ""
            else:
                key = self.value(p, "basedOn")
            if not key:
                break
            if key in seen:
                return "blocked", False
            seen.add(key)
            p = self.styles.get(key)
            if role is None:
                role = _role(key)
                if p is not None:
                    name_role = _role(self.value(p, "name"))
                    if role and name_role and role != name_role:
                        return "blocked", False
                    role = role or name_role
        if role is None or role.startswith("heading"):
            if outline == "9":
                role = None
            elif outline and re.fullmatch("[0-8]", outline):
                role = "heading" + str(int(outline) + 1)
        return role or "text", bool(before)

    def paragraph(self, p):
        w = self.w
        role, before = self.properties(p)
        words = []
        pictures = 0
        after = False
        for node in p.iter():
            if node.tag == w + "br" and node.get(w + "type") == "page":
                if words or pictures:
                    after = True
                else:
                    before = True
            elif node.tag == w + "t" and node.text and node.text.strip():
                if after:
                    # An XML paragraph cannot be divided between two ranges.
                    role = "split_text" if role in ("text", "split_text") else "blocked"
                words.append(node.text)
            elif node.tag in (w + "drawing", w + "pict"):
                pictures += 1
                if after or not _single_picture(node):
                    role = "blocked"
            elif node.tag in (w + "footnoteReference", w + "endnoteReference", w + "txbxContent",
                              w + "object", w + "del", w + "ins", w + "tbl", w + "commentReference",
                              "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath",
                              "{http://schemas.openxmlformats.org/drawingml/2006/main}t"):
                role = "blocked"
        if role in ("blocked", "split_text"):
            return role, "", before, after
        if pictures:
            return ("image" if pictures == 1 and not words else "blocked"), "", before, after
        if not words:
            return "", "", before, after
        text = "".join(words).strip()
        # An unstyled chapter start is evidence against copying the surrounding
        # prose, never evidence for selecting a section by itself.
        if role == "text" and _CHAPTER.match(text):
            role = "blocked"
        label = _key(text) if role.startswith("heading") or role.endswith("_title") else ""
        return role, label, before, after

    def toc_control(self, node):
        """Require actual, styled results inside a Word table-of-contents control."""
        w = self.w
        gallery = node.find(f"{w}sdtPr/{w}docPartObj/{w}docPartGallery")
        content = node.find(w + "sdtContent")
        if gallery is None or content is None or _key(gallery.get(w + "val", "")) not in _LABELS["contents"]:
            return False
        entries = False
        for block in self.blocks(content):
            if block.role == "contents":
                entries = True
            elif entries or not _list_title(block, "contents"):
                return False
        return entries

    def section_pages(self, body):
        """Indices where a Word section starts on a new page.

        A paragraph's sectPr ends that section, but its type describes how
        that section *started*. Read the next sectPr for the following one.
        The final section uses the body's trailing sectPr, defaulting to
        nextPage even when Word omitted that element.
        """
        w = self.w
        start = 0
        for i, node in enumerate(body):
            if node.tag == w + "p":
                props = node.find(f"{w}pPr/{w}sectPr")
                if props is None:
                    continue
            elif node.tag == w + "sectPr":
                props = node
            else:
                continue
            if start and self.value(props, "type") in ("", "nextPage", "oddPage", "evenPage"):
                yield start
            start = i + 1
        if 0 < start < len(body):
            yield start

    def blocks(self, body):
        w = self.w
        pages = set(self.section_pages(body)) if body.tag == w + "body" else set()
        before = section = False
        for i, node in enumerate(body):
            if i in pages:
                before = section = True
            if node.tag == w + "sectPr" and i == len(body) - 1:
                continue
            if node.tag in (w + "bookmarkStart", w + "bookmarkEnd"):
                continue
            if node.tag == w + "p":
                role, label, start, end = self.paragraph(node)
                before |= start
                if role:
                    yield _Block(i, role, label, before, section)
                    before = section = False
                before |= end
            else:
                control = node.tag == w + "sdt" and body.tag == w + "body" and self.toc_control(node)
                yield _Block(i, "toc_control" if control else "blocked", "", before, section)
                before = section = False


def _list_title(block, category):
    style = "toc_title" if category == "contents" else "index_title"
    return (block.role == style or block.role.startswith("heading")) and block.label in _LABELS[category]


def _prose_end(blocks, i, category, top, has_body, ambiguous_pages):
    """Require the entire passage to have a reliable end before copying it."""
    roles = ("text", "copyright") if category == "copyright" else ("text",)
    end = i + 1
    while end < len(blocks) and blocks[end].role in roles and not blocks[end].page_before:
        end += 1
    if end == len(blocks):
        if category == "acknowledgments" and has_body:
            return end
        return None
    boundary = blocks[end]
    if boundary.section_before or boundary.role in (top, "toc_title", "index_title", "toc_control",
                                                    "contents", "index", "copyright"):
        return end
    if category == "copyright":
        return end if boundary.page_before else None
    # This may be the next page of the very same passage, or the start
    # of unstyled body text. Never preserve just the first page.
    if ambiguous_pages is not None and boundary.role in ("text", "split_text"):
        ambiguous_pages.add(category)
    return None


def regions(body, styles, categories, *, ambiguous_pages=None):
    """Return ordered (start, exclusive end, category, reason) body-child ranges.

    Optionally collect the requested categories skipped over ambiguous page
    breaks. A second match of the same category can still be preserved.
    """
    blocks = list(_Reader(body, styles).blocks(body))
    selected = set(categories)
    found = []

    def add(i, j, category, reason):
        if category in selected:
            found.append((blocks[i].index, blocks[j - 1].index + 1, category, reason))

    n = len(blocks)
    i = 0
    if n > 1 and blocks[0].role == "image" and blocks[1].page_before:
        add(0, 1, "cover", "DOCX opening image on a separate page")
        i = 1
    if i < n and blocks[i].role == "title":
        j = i + 1
        while j < n and blocks[j].role in ("title", "credit") and not blocks[j].page_before:
            j += 1
        add(i, j, "titlepage", "DOCX opening Title and credits")
        i = j

    # A heading inside a chapter can be a discussion of a preface or the
    # index. Only a top-level heading can open a section of ordinary prose.
    top = min((b.role for b in blocks if b.role.startswith("heading")), default=None)
    has_body = False
    while i < n:
        block = blocks[i]
        j = i + 1
        if block.role in ("contents", "toc_control", "index", "copyright"):
            kind = "contents" if block.role == "toc_control" else block.role
            while j < n and blocks[j].role == block.role:
                j += 1
            first = i
            if i and kind != "copyright" and _list_title(blocks[i - 1], kind):
                first -= 1
            reason = ("DOCX table of contents control" if block.role == "toc_control"
                      else "DOCX dedicated paragraph styles")
            add(first, j, kind, reason)
        elif block.role == top:
            category = next((k for k in ("preface", "acknowledgments", "copyright")
                             if block.label in _LABELS[k]), None)
            if (j < n and blocks[j].role == "text"
                    and not any(block.label in labels for labels in _LABELS.values())):
                has_body = True
            if category in selected:
                end = _prose_end(blocks, i, category, top, has_body, ambiguous_pages)
                if end is not None and end > j:
                    j = end
                    add(i, j, category, "DOCX heading and closed section")
        i = j
    return found
