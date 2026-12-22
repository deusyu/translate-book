"""Find closed EPUB sections in Calibre HTML, before Pandoc drops their structure.

Keep the whole book together for the existing note/link conversion. Only markers
created for this conversion can turn into offsets in the resulting Markdown.
"""
from html import escape
from html.parser import HTMLParser
import re
import secrets


RULES_VERSION = 3
CATEGORIES = ('cover', 'titlepage', 'copyright', 'contents', 'preface', 'acknowledgments', 'index')

# DOCX, Markdown and PDF use the same vocabulary for named headings.
CHAPTER_START = re.compile(r"chapter\s|第\s*[0-9０-９〇零一二三四五六七八九十百千万萬两兩]+\s*章", re.I)
HEADING_LABELS = {
    "preface": {"preface", "foreword", "前言", "序", "序言", "序文"},
    "acknowledgments": {"acknowledgments", "acknowledgements", "致谢", "致謝", "鸣谢", "鳴謝"},
    "copyright": {"copyright", "copyrightpage", "imprint", "版权", "版權", "版权页", "版權頁",
                  "版权声明", "版權聲明", "出版说明", "出版說明"},
    "contents": {"contents", "tableofcontents", "目录", "目錄", "目次"},
    "index": {"index", "索引"},
}

_TITLE_TYPES = {"titlepage", "halftitlepage"}

_TYPES = {
    "cover": "cover", "frontcover": "cover", "backcover": "cover", "back-cover": "cover",
    "titlepage": "titlepage", "halftitlepage": "titlepage",
    "copyright-page": "copyright", "imprint": "copyright", "colophon": "copyright",
    "license": "copyright", "toc": "contents", "preface": "preface", "foreword": "preface",
    "acknowledgments": "acknowledgments", "acknowledgements": "acknowledgments", "index": "index",
}
_BODY = {"bodymatter", "chapter", "part", "introduction", "prologue", "epilogue", "appendix",
         "epigraph", "afterword", "poem", "z3998:poem",
         "endnotes", "footnote", "endnote", "rearnote", "noteref", "bibliography", "glossary", "loi"}
_CONTAINERS = {"body", "main", "article", "section", "div"}
_SECTION_BLOCKS = _CONTAINERS | {"aside"}
_PLACEHOLDER_TAGS = {"a", "span", "p", "div", "section", "br"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
         "meta", "param", "source", "track", "wbr"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_CHAPTER_LINK = re.compile(
    r"chapter\s+(?:[ivxlcdm]+|\d+)\b|第\s*(?:[0-9０-９]+|[〇零一二三四五六七八九十百千万萬两兩]+)\s*章",
    re.I,
)


class _Element:
    def __init__(self, tag, attrs, start):
        self.tag = tag
        self.attrs = dict(attrs)
        self.start = start
        self.children = []
        self.types = set()
        for name, value in attrs:
            for word in (value or "").lower().split():
                if name in ("type", "epub:type"):
                    self.types.add(word)
                elif name == "role" and word.startswith("doc-"):
                    self.types.add(word[4:])

    def descendants(self):
        for child in self.children:
            if isinstance(child, _Element):
                yield child
                yield from child.descendants()

    def text(self):
        return " ".join(c if isinstance(c, str) else c.text() for c in self.children).strip()


class HtmlBook(HTMLParser):
    """Use offsets into the original HTML. Do not reserialize the rest of the book."""

    def __init__(self, html, format_name="EPUB"):
        super().__init__()
        self.format_name = format_name
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer("\n", html)]
        self.ids = {}
        self.root = _Element("", [], 0)
        self.stack = [self.root]
        self.feed(html)
        self.close()
        if len(self.stack) != 1:
            raise ValueError(f"Unclosed HTML element while finding {self.format_name} sections")

    def _offset(self):
        row, col = self.getpos()
        return self.lines[row - 1] + col

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].children.append(data.strip())

    def handle_starttag(self, tag, attrs):
        el = _Element(tag, attrs, self._offset())
        if len(el.attrs) != len(attrs):
            raise ValueError(f"Duplicate HTML attribute while finding {self.format_name} sections")
        el.open_end = el.end = el.start + len(self.get_starttag_text())
        self.stack[-1].children.append(el)
        name = el.attrs.get('id')
        if name:
            self.ids[name] = el.start if name not in self.ids else -1
        if tag not in _VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if self.stack[-1].tag != tag:
            raise ValueError(f"Unbalanced HTML while finding {self.format_name} sections")
        self.stack.pop().end = self.html.index(">", self._offset()) + 1


def _cover_image(el):
    """Unwrap just the single-raster cover produced by ebookmaker.

    Pandoc's data-URI SVG loses its base URL, so the nested relative href
    breaks in a browser and in Calibre. Never flatten a drawing, a crop or a
    transformation. Match only a full viewBox with one plain local image.
    """
    while el.tag in _CONTAINERS and len(el.children) == 1 and isinstance(el.children[0], _Element):
        el = el.children[0]
    if el.tag != "svg":
        return None
    svg = el.attrs
    common = {"width", "height", "preserveaspectratio", "aria-label", "alt", "title"}
    if (svg.keys() - common - {"version", "viewbox", "class", "xmlns", "xmlns:xlink"} or
            svg.get("class") not in (None, "calibre") or
            svg.get("xmlns", "http://www.w3.org/2000/svg") != "http://www.w3.org/2000/svg" or
            svg.get("xmlns:xlink", "http://www.w3.org/1999/xlink") != "http://www.w3.org/1999/xlink"):
        return None
    images, labels = [], []
    for child in el.children:
        if not isinstance(child, _Element):
            return None
        if child.tag == "image" and not child.children:
            images.append(child.attrs)
        elif (child.tag in ("title", "desc") and not child.attrs
              and all(isinstance(c, str) for c in child.children)):
            labels.append(child.text())
        else:
            return None
    if len(images) != 1:
        return None
    image = images[0]
    if (image.keys() - common - {"href", "xlink:href", "x", "y"}
            or ("href" in image) == ("xlink:href" in image)):
        return None
    path = image.get("href") or image.get("xlink:href") or ""
    if not re.fullmatch(r"images/[A-Za-z0-9_-]+\.(?i:jpe?g|png|gif|webp)", path, re.ASCII):
        return None
    width, height = image.get("width"), image.get("height")
    if (not all(re.fullmatch(r"[1-9][0-9]*", v or "") for v in (width, height)) or
            (svg.get("viewbox") or "").split() != ["0", "0", width, height] or
            (svg.get("width"), svg.get("height")) not in ((None, None), ("100%", "100%"), (width, height)) or
            image.get("x", "0") != "0" or image.get("y", "0") != "0"):
        return None
    for attrs in (svg, image):
        if attrs.get("preserveaspectratio", "xMidYMid meet") != "xMidYMid meet":
            return None
        labels.extend(attrs.get(key) for key in ("alt", "aria-label", "title"))
    alt = " ".join(dict.fromkeys(label for label in labels if label))
    return el.start, el.end, f'<img src="{path}" alt="{escape(alt, quote=True)}" />'


def _kind(el):
    """Class names are not EPUB semantics. Two known generator wrappers have
    independent evidence: an image-only cover, or a delimited license notice.
    """
    kinds = {_TYPES[t] for t in el.types if t in _TYPES}
    if kinds:
        if len(kinds) == 1:
            return kinds.pop(), "EPUB " + sorted(el.types.intersection(_TYPES))[0]
        return None
    classes = (el.attrs.get("class") or "").split()
    if "x-ebookmaker-coverpage" in classes:
        images = [c for c in el.descendants() if c.tag in ("img", "svg")]
        if len(images) == 1 and ((images[0].tag == "img" and images[0].attrs.get("src") and not el.text())
                                 or _cover_image(el)):
            return "cover", "image-only ebookmaker cover"
    if "pg-boilerplate" in classes:
        text = " ".join(el.text().upper().split())
        if (text.startswith("THE PROJECT GUTENBERG EBOOK OF ") and
                re.search(r"\*\*\* START OF THE PROJECT GUTENBERG EBOOK [^*]+\*\*\*$", text)):
            return "copyright", "Gutenberg notice"
        if (re.match(r"\*\*\* END OF THE PROJECT GUTENBERG EBOOK [^*]+\*\*\*", text) and
                re.search(r"THE FULL PROJECT GUTENBERG™? LICENSE\b", text)):
            return "copyright", "Gutenberg license"
    return None


def _printed_contents(parent, index, ids):
    """An untyped contents page must consist entirely of chapter links.
    Close at a sibling heading/section or the end of a page wrapper.
    """
    children = parent.children
    heading = children[index]
    label = heading.text().lower().rstrip(".")
    if label not in ("contents", "table of contents") and not re.fullmatch(r"目\s*[录錄次]", label):
        return None
    links = []

    def is_entry(node):
        if isinstance(node, str) or node.types & (_BODY | _TITLE_TYPES):
            return False
        if node.tag == "a":
            href = node.attrs.get("href") or ""
            if not href.startswith("#") or not _CHAPTER_LINK.match(node.text()):
                return False
            links.append(href[1:])
            return True
        return node.tag in ("p", "ol", "ul", "li", "br", "span") and all(is_entry(c) for c in node.children)

    for i in range(index + 1, len(children)):
        node = children[i]
        if isinstance(node, _Element) and (node.tag in ("section", "article") or
                                           node.tag in _HEADINGS and node.tag <= heading.tag):
            end = node.start
            break
        if not is_entry(node):
            return None
    else:
        # Calibre wraps each standalone XHTML page in a div. Keep both
        # markers inside it, and require every target to be on a later page.
        if parent.tag not in _CONTAINERS or not links:
            return None
        end = children[-1].end
    if len(set(links)) >= 3 and all(ids.get(link, -1) >= end for link in links):
        return heading.start, end, "contents", "printed TOC links"
    return None


def _placeholder(el):
    """Leave empty anchors in the HTML without expecting a Markdown block.

    Only skip known empty wrappers. An image or other non-text content that
    disappears in Pandoc must still trigger the empty-region check in extract().
    """
    for child in el.children:
        if isinstance(child, str):
            if child.replace("\ufeff", "").strip():
                return False
        elif child.tag not in _PLACEHOLDER_TAGS or child.attrs.get("href") or not _placeholder(child):
            return False
    return True


def _conflicts(child, category):
    # Even an unfamiliar typed subsection can be a separate work. Inline
    # credits, headings and publisher logos are normal title-page metadata.
    if child.tag == "nav" or child.types & _BODY:
        return True
    if child.tag in _SECTION_BLOCKS:
        return bool(child.types)
    return child.tag == "p" and any(_TYPES[t] != category for t in child.types if t in _TYPES)


def _regions(parent, ids, selected, *, explicit_only=False):
    for i, el in enumerate(parent.children):
        if isinstance(el, str):
            continue
        if not explicit_only and el.tag in _HEADINGS and "contents" in selected:
            region = _printed_contents(parent, i, ids)
            if region:
                yield region
        if el.tag == "html":
            yield from _regions(el, ids, selected, explicit_only=explicit_only)
            continue
        if el.tag not in _CONTAINERS and not (el.tag == "p" and el.types & _TITLE_TYPES):
            continue
        if el.types & _BODY:
            continue
        # Inside a known section, only an explicit nested section can take
        # precedence. Do not infer one from a heading or generator classes.
        if explicit_only and not el.types.intersection(_TYPES):
            if not el.types.difference({"frontmatter", "backmatter"}):
                yield from _regions(el, ids, selected, explicit_only=True)
            continue
        kind = _kind(el)
        if kind:
            # Ambiguous nesting cannot claim a whole chapter (or another
            # independently selectable section) for the wrapper's category.
            if (kind[0] in selected and not _placeholder(el)
                    and not any(_conflicts(c, kind[0]) for c in el.descendants())):
                yield el.start, el.end, *kind
            else:
                yield from _regions(el, ids, selected, explicit_only=True)
        elif not el.types.intersection(_TYPES):
            yield from _regions(el, ids, selected)


def _protect_title(el):
    # Pandoc discards even the *contents* of a titlepage or halftitlepage.
    # Retain all unrelated attributes, in particular any link target.
    attrs = []
    for key, value in el.attrs.items():
        if key in ("type", "epub:type"):
            value = " ".join(t for t in (value or "").split() if t.lower() not in _TITLE_TYPES)
            if not value:
                continue
        attrs.append(" " + key + ('="' + escape(value, quote=True) + '"' if value is not None else ''))
    return "<" + el.tag + "".join(attrs) + ">"


def _needs_protection(el, legacy):
    if not el.types & _TITLE_TYPES or el.end == el.open_end:
        return False
    if el.tag == "p":
        return True
    if el.tag not in _CONTAINERS:
        return False
    # Only the old full-translation path skipped standalone title containers.
    return not legacy or bool(el.types & _BODY) or any(_conflicts(c, None) for c in el.descendants())


def protect_legacy_titles(html):
    """Reproduce the earlier draft's full-translation input for cache recovery."""
    return _annotate(html, set(), legacy=True)[0]


class RubyTags:
    """Carry only the names of ruby tags through Pandoc's HTML reader.

    That reader fuses base and reading. Keep the text, links and formatting
    on the usual Pandoc path, and put back bare inline tags in Markdown.
    """

    def __init__(self):
        self.nonce = "TBRUBY" + secrets.token_hex(16).upper()

    def edits(self, html, el):
        if el.tag == "ruby":
            yield from self._pair(html, el)
        if el.tag in ("ruby", "rtc"):
            for child in el.children:
                if isinstance(child, _Element) and child.tag in ("rb", "rt", "rp", "rtc"):
                    yield from self._pair(html, child)

    def _pair(self, html, el):
        if el.open_end != el.end:
            yield el.start, el.open_end, self.nonce + "S" + el.tag + "X"
            yield html.rindex("<", el.open_end, el.end), el.end, self.nonce + "E" + el.tag + "X"

    def restore(self, text):
        def tag(match):
            return ("</" if match[1] == "E" else "<") + match[2] + ">"

        text = re.sub(self.nonce + r"([SE])(ruby|rb|rt|rp|rtc)X", tag, text)
        if self.nonce in text:
            raise ValueError("Damaged EPUB ruby marker")
        return text


def annotate(html, categories, *, ruby=None):
    """Protect titles for all EPUBs and mark only requested original sections."""
    selected = set(categories)
    if selected.difference(CATEGORIES):
        raise ValueError("Unknown EPUB section category")
    return _annotate(html, selected, ruby=ruby)


def _annotate(html, selected, *, legacy=False, ruby=None):
    if not selected and ruby is None and "titlepage" not in html.lower():
        return html, None
    try:
        book = HtmlBook(html)
    except ValueError:
        if selected:
            raise
        # Full translation can still use Pandoc's tolerant reader.
        return html, None
    regions = list(_regions(book.root, book.ids, selected)) if selected else []
    edits = []
    covers = {start for start, _, kind, _ in regions if kind == "cover"}
    for el in book.root.descendants():
        if ruby is not None:
            edits.extend(ruby.edits(html, el))
        if el.start in covers:
            image = _cover_image(el)
            if image:
                edits.append(image)
        if _needs_protection(el, legacy):
            edits.append((el.start, el.open_end, _protect_title(el)))
    return mark_html(html, regions, "EPUB", edits)


def mark_html(html, regions, format_name, replacements=()):
    """Carry source ranges through one whole-book Pandoc pass."""
    nonce = "TBSECTION" + secrets.token_hex(16).upper() if regions else None
    if nonce and nonce in html:
        raise ValueError(f"{format_name} section marker collision")
    edits = []
    for n, (a, b, _, _) in enumerate(regions):
        if a >= b or n and a < regions[n - 1][1]:
            raise ValueError(f"Overlapping {format_name} sections")
        edits.extend([(a, a, f"<p>{nonce}{2 * n}X</p>"), (b, b, f"<p>{nonce}{2 * n + 1}X</p>")])
    edits.extend(replacements)
    parts = []
    pos = 0
    for start, end, replacement in sorted(edits, key=lambda edit: edit[:2]):
        parts.extend([html[pos:start], replacement])
        pos = end
    parts.append(html[pos:])
    return "".join(parts), (nonce, regions) if regions else None


def extract(markdown, state, format_name="EPUB"):
    """Return clean Markdown and nonoverlapping (start, end, category, reason)
    spans. Offsets are Python character indices, with end exclusive.
    """
    if state is None:
        return markdown, []
    nonce, regions = state
    markers = list(re.finditer(r"^" + nonce + r"[0-9]+X$", markdown, re.M))
    if (len(markers) != 2 * len(regions) or markdown.count(nonce) != len(markers) or
            any(m.group() != f"{nonce}{i}X" for i, m in enumerate(markers))):
        raise ValueError(f"{format_name} section markers are missing, repeated, out of order or not on separate lines")

    # Being alone on a line is insufficient in a fenced block, table or raw HTML.
    # Use the same top-level boundaries as the bilingual marker pass.
    from bilingual import Scanner, START
    kinds = Scanner().scan(markdown)
    if any(kind != START for line, kind in zip(markdown.split("\n"), kinds) if line.startswith(nonce)):
        raise ValueError(f"{format_name} section boundary inside another Markdown block")

    parts, spans = [], []
    pos = length = 0
    for i in range(len(markers) + 1):
        end = markers[i].start() if i < len(markers) else len(markdown)
        piece = markdown[pos:end].strip("\n")
        if i % 2 and not piece.strip():
            raise ValueError(f"{format_name} section is empty after conversion")
        if piece:
            if parts:
                parts.append("\n\n")
                length += 2
            # The whole-book footnote pass can pull a definition into this
            # section from elsewhere, even from untyped numeric links. Its
            # original boundary is then unknown. Keep the text translatable.
            if i % 2 and not re.search(r"^\[\^\d+\]:", piece, re.M):
                spans.append((length, length + len(piece), *regions[i // 2][2:]))
            parts.append(piece)
            length += len(piece)
        pos = markers[i].end() if i < len(markers) else end
    return "".join(parts), spans
