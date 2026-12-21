"""Carry Word section boundaries through Calibre in a private DOCX copy."""
import secrets
import shutil
import zipfile
from xml.etree import ElementTree as ET
from xml.parsers import expat

import docx_sections


_DOCUMENT = "word/document.xml"
_STYLES = "word/styles.xml"
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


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


def _mark(xml, count, regions, nonce):
    offsets = _body_offsets(xml)
    if len(offsets) != count + 1:
        raise ValueError("Cannot locate DOCX section boundaries")
    encoding = "ascii"
    if xml.startswith((b"\xff\xfe", b"<\0")):
        encoding = "utf-16-le"
    elif xml.startswith((b"\xfe\xff", b"\0<")):
        encoding = "utf-16-be"
    parts, pos = [], 0
    for n, (a, b, _, _) in enumerate(regions):
        if not 0 <= a < b <= count or offsets[a] < pos:
            raise ValueError("Invalid or overlapping DOCX sections")
        for index, number in ((a, 2 * n), (b, 2 * n + 1)):
            parts.append(xml[pos:offsets[index]])
            pos = offsets[index]
            marker = f'<w:p xmlns:w="{_WORD}"><w:r><w:t>{nonce}{number}X</w:t></w:r></w:p>'
            parts.append(marker.encode(encoding))
    parts.append(xml[pos:])
    return b"".join(parts)


def marked_copy(source, target, categories, *, ambiguous_pages=None):
    """Return the DOCX Calibre should read and the expected marker sequence."""
    try:
        with zipfile.ZipFile(source) as book:
            names = book.namelist()
            if names.count(_DOCUMENT) != 1 or names.count(_STYLES) > 1:
                raise ValueError("Missing or ambiguous DOCX document or styles")
            xml = book.read(_DOCUMENT)
            root = ET.fromstring(xml)
            if root.tag == "{http://purl.oclc.org/ooxml/wordprocessingml/main}document":
                raise ValueError("DOCX selection does not support Strict OOXML. "
                                 "Save a copy as Word Document (.docx) and try again.")
            bodies = root.findall(f"{{{_WORD}}}body")
            if root.tag != f"{{{_WORD}}}document" or len(bodies) != 1:
                raise ValueError("Cannot identify a single Word document body for DOCX selection")
            styles = ET.fromstring(book.read(_STYLES)) if _STYLES in names else None
            regions = docx_sections.regions(bodies[0], styles, categories, ambiguous_pages=ambiguous_pages)
            if not regions:
                return source, None
            nonce = "TBSECTION" + secrets.token_hex(16).upper()
            marked = _mark(xml, len(bodies[0]), regions, nonce)
            with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as out:
                for item in book.infolist():
                    if item.filename == _DOCUMENT:
                        out.writestr(_DOCUMENT, marked)
                    else:
                        with book.open(item) as src, out.open(item.filename, "w") as dst:
                            shutil.copyfileobj(src, dst)
            return target, (nonce, regions)
    except (ET.ParseError, expat.ExpatError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Cannot read DOCX sections: {exc}") from exc
