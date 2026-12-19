"""Repair dangling Type 3 font references in Calibre's untagged PDF 1.4 output.

Calibre 9.5 can free a shared font descriptor while some Type 3 subsets
still point at it. In an untagged document this entry is optional (PDF
Reference 1.7, Table 5.9). Never guess which other subset uses the same font.
"""

import mmap
import os
import re
import stat


# Match only the single, classic xref table and the compact dictionaries
# emitted by this writer. In particular no incremental or encrypted trailers.
_TRAILER = re.compile(
    rb"trailer\n<<(?:/ID\[<[A-Fa-f0-9]+><[A-Fa-f0-9]+>\])?"
    rb"/Info 1 0 R/Root (\d{1,10}) 0 R/Size (\d{1,10})>>\nstartxref\n(\d{1,10})\n%%EOF\n\Z"
)
_TYPE3 = re.compile(
    rb"(\d{1,10}) 0 obj\n<</Type/Font/CIDToGIDMap/Identity/CharProcs<<[/A-Za-z0-9 ]+>>"
    rb"/Encoding<</Type/Encoding/Differences\[[/A-Za-z0-9 ]+\]>>/FirstChar \d+/FontBBox\[[0-9 .-]+\]"
    rb"(/FontDescriptor (\d{1,10}) 0 R)/FontMatrix\[[0-9 .-]+\]/LastChar \d+"
    rb"/Subtype/Type3/ToUnicode \d+ 0 R/Widths\[[0-9 .-]+\]>>\nendobj\n"
)


def _dangling_descriptors(pdf):
    if pdf[:9] != b"%PDF-1.4\n":
        return []
    trailer = _TRAILER.search(pdf, max(0, len(pdf) - 512))
    if not trailer:
        return []
    root, size, start = map(int, trailer.groups())
    header = b"xref\n0 %d\n" % size
    rows = start + len(header)
    if pdf[start:rows] != header or rows + 20 * size != trailer.start():
        return []

    def row(index):
        offset = rows + 20 * index
        return pdf[offset:offset + 20]

    # Only follow objects explicitly listed in the xref. Never search text,
    # images or other streams for bytes resembling a font dictionary.
    repairs = []
    if size < 3 or row(1) != b"0000000015 00000 n \n":
        return []
    info_end = pdf.find(b"\nendobj\n", 15, 65536)
    if info_end < 0 or not re.search(rb"/Producer\(calibre [\d.]+\)(?:/|>>)", pdf[15:info_end]):
        return []

    catalog = None
    previous = 0
    for index in range(size):
        entry = row(index)
        if not re.fullmatch(rb"\d{10} \d{5} [nf] \n", entry):
            return []
        if entry[17:18] == b"f":
            continue
        offset, generation = int(entry[:10]), int(entry[11:16])
        # Calibre writes live objects in order, without gaps. Reject the
        # entire table if a bad offset could lead into another object.
        if not previous < offset < start or (index != 1 and pdf[offset - 7:offset] != b"endobj\n"):
            return []
        previous = offset
        head = b"%d %d obj\n" % (index, generation)
        if pdf[offset:offset + len(head)] != head:
            return []
        if index == root:
            catalog = re.match(rb"%d 0 obj\n<</Type/Catalog[^<>\n]*>>\nendobj\n" % root,
                               pdf[offset:offset + 4096])
            if not catalog or any(key in catalog[0] for key in (b"/MarkInfo", b"/StructTreeRoot", b"/AcroForm")):
                return []
        font = _TYPE3.match(pdf, offset, start)
        if font and int(font[1]) == index:
            target = int(font[3])
            if 0 < target < size and row(target)[11:] == b"00001 f \n":
                repairs.append(font.span(2))
    return repairs if catalog else []


def repair_pdf_fonts(work_dir, name):
    """Only touch the publisher's private output, before its atomic rename."""
    fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW, dir_fd=work_dir.fileno())
    with os.fdopen(fd, "r+b") as output:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("Expected a private PDF output")
        if info.st_size == 0:
            return
        with mmap.mmap(output.fileno(), 0) as pdf:
            for start, end in _dangling_descriptors(pdf):
                # Same length keeps every xref offset and stream byte intact.
                pdf[start:end] = b" " * (end - start)
