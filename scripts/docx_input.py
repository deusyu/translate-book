"""Carry Word section boundaries and source code through Calibre in a private copy."""
import html
import re
import secrets
import shutil
import zipfile
from xml.etree import ElementTree as ET
from xml.parsers import expat

import docx_sections


_DOCUMENT = "word/document.xml"
_STYLES = "word/styles.xml"
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_WORD}}}"


def _code_text(paragraph):
    """Only replace plain text runs. Leave pictures, fields, links and notes to Calibre."""
    parts = []
    for run in paragraph:
        if run.tag == _W + "pPr":
            if run.find(_W + "sectPr") is not None or run.find(_W + "numPr") is not None:
                return None
            continue
        if run.tag != _W + "r":
            return None
        for node in run:
            if node.tag == _W + "rPr":
                if node.find(_W + "vanish") is not None or node.find(_W + "webHidden") is not None:
                    return None
                continue
            if node.tag == _W + "t":
                parts.append(node.text or "")
            elif node.tag == _W + "tab":
                parts.append("\t")
            elif node.tag in (_W + "br", _W + "cr") and node.get(_W + "type", "textWrapping") == "textWrapping":
                parts.append("\n")
            else:
                return None
    return "".join(parts)


def _code_paragraphs(body, styles):
    """Recognize Word's Source Code paragraph style by id or displayed name."""
    ids = {"SourceCode"}
    if styles is not None:
        for style in styles.findall(_W + "style"):
            name = style.find(_W + "name")
            if (style.get(_W + "styleId") and style.get(_W + "type", "paragraph") == "paragraph" and name is not None
                    and "".join(name.get(_W + "val", "").casefold().split()) == "sourcecode"):
                ids.add(style.get(_W + "styleId"))
    for index, paragraph in enumerate(body):
        if paragraph.tag != _W + "p":
            continue
        style = paragraph.find(f"{_W}pPr/{_W}pStyle")
        if style is not None and style.get(_W + "val") in ids:
            text = _code_text(paragraph)
            if text and text.strip():
                yield index, text


def restore_code(path, code):
    """Restore escaped code before caching HTML, so no private markers are needed on resume."""
    if not code:
        return
    with open(path, encoding="utf-8") as f:
        source = f.read()
    remaining = dict(code)

    def replace(match):
        if match[1] not in code:
            return match[0]
        text = remaining.pop(match[1], None)
        if text is None:
            raise ValueError("Unexpected DOCX code marker after conversion")
        # Pandoc expands literal tabs and strips a final newline when reading HTML.
        escaped = html.escape(text, quote=False).replace("\t", "&#9;")
        # Pandoc 3.15 treats a bare pre as prose with hard line breaks.
        return '<pre class="sourceCode"><code>' + escaped + '\n</code></pre>'

    pattern = r'<p(?:\s[^>]*)?>\s*(TBCODE[A-F0-9]+X)\s*</p>'
    result = re.sub(pattern, replace, source)
    if remaining:
        raise ValueError("Cannot locate DOCX code paragraphs after conversion")
    with open(path, "w", encoding="utf-8") as f:
        f.write(result)


def _body_offsets(xml):
    """Byte positions of the body children and the closing tag.

    Splice into the original bytes. Reserializing the whole document can
    change prefixes referenced by Word's markup compatibility attributes.
    """
    parser = expat.ParserCreate(namespace_separator="}")
    stack, offsets = [], []
    body = _WORD + "}body"

    def start(tag, attrs):
        if len(stack) == 2 and stack[-1] == body:
            offsets.append(parser.CurrentByteIndex)
        stack.append(tag)

    def end(tag):
        if len(stack) == 2 and tag == body:
            offsets.append(parser.CurrentByteIndex)
        stack.pop()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(xml, True)
    return offsets


def _mark(xml, count, regions, nonce, replacements):
    offsets = _body_offsets(xml)
    if len(offsets) != count + 1:
        raise ValueError("Cannot locate DOCX section boundaries")
    encoding = "ascii"
    if xml.startswith((b"\xff\xfe", b"<\0")):
        encoding = "utf-16-le"
    elif xml.startswith((b"\xfe\xff", b"\0<")):
        encoding = "utf-16-be"
    edits = []
    for n, (a, b, _, _) in enumerate(regions):
        if not 0 <= a < b <= count or (n and a < regions[n - 1][1]):
            raise ValueError("Invalid or overlapping DOCX sections")
        for index, number in ((a, 2 * n), (b, 2 * n + 1)):
            edits.append((index, index, f"{nonce}{number}X"))
    edits.extend((i, i + 1, marker) for i, marker in replacements.items())
    parts, pos = [], 0
    # At the same index insert boundaries in the original order, then replace code.
    for start, end, text in sorted(edits, key=lambda edit: edit[0]):
        parts.append(xml[pos:offsets[start]])
        pos = offsets[end]
        marker = f'<w:p xmlns:w="{_WORD}"><w:r><w:t>{text}</w:t></w:r></w:p>'
        parts.append(marker.encode(encoding))
    parts.append(xml[pos:])
    return b"".join(parts)


def marked_copy(source, target, categories, *, ambiguous_pages=None, code=None):
    """Return the DOCX Calibre should read and the expected marker sequence."""
    try:
        with zipfile.ZipFile(source) as book:
            names = book.namelist()
            if names.count(_DOCUMENT) != 1 or names.count(_STYLES) > 1:
                if not categories:
                    return source, None
                raise ValueError("Missing or ambiguous DOCX document or styles")
            xml = book.read(_DOCUMENT)
            root = ET.fromstring(xml)
            if not categories and root.tag != _W + "document":
                return source, None
            if root.tag == "{http://purl.oclc.org/ooxml/wordprocessingml/main}document":
                raise ValueError("DOCX selection does not support Strict OOXML. "
                                 "Save a copy as Word Document (.docx) and try again.")
            bodies = root.findall(_W + "body")
            if root.tag != _W + "document" or len(bodies) != 1:
                raise ValueError("Cannot identify a single Word document body for DOCX selection")
            styles = ET.fromstring(book.read(_STYLES)) if _STYLES in names else None
            regions = (docx_sections.regions(bodies[0], styles, categories, ambiguous_pages=ambiguous_pages)
                       if categories else [])
            replacements = {}
            if code is not None:
                prefix = "TBCODE" + secrets.token_hex(16).upper()
                for i, text in _code_paragraphs(bodies[0], styles):
                    replacements[i] = f"{prefix}{i}X"
                    code[replacements[i]] = text
            if not regions and not replacements:
                return source, None
            nonce = "TBSECTION" + secrets.token_hex(16).upper()
            marked = _mark(xml, len(bodies[0]), regions, nonce, replacements)
            with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as out:
                for item in book.infolist():
                    if item.filename == _DOCUMENT:
                        out.writestr(_DOCUMENT, marked)
                    else:
                        with book.open(item) as src, out.open(item.filename, "w") as dst:
                            shutil.copyfileobj(src, dst)
            return target, (nonce, regions) if regions else None
    except (ET.ParseError, expat.ExpatError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Cannot read DOCX sections: {exc}") from exc
