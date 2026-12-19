import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calibre_html_publish as publish  # noqa: E402


# A small version of Calibre's Type 3 subsets. The broken one refers to a
# descriptor that Calibre marked free. The embedded lookalike is stream data.
FONT = (
    b"<</Type/Font/CIDToGIDMap/Identity/CharProcs<</g0 6 0 R>>"
    b"/Encoding<</Type/Encoding/Differences[ 0/g0]>>/FirstChar 0/FontBBox[ 0 0 10 -10]"
    b"/FontDescriptor 5 0 R/FontMatrix[ 0.001 0 0 -0.001 0 0]/LastChar 0"
    b"/Subtype/Type3/ToUnicode 6 0 R/Widths[ 1000]>>"
)
DANGLING = b"/FontDescriptor 5 0 R"


def example(font=FONT, catalog=b"", trailer=b"", producer=b"calibre 9.5.0"):
    stream = b"3 0 obj\n" + FONT + b"\nendobj\n"
    objects = [
        b"<</Producer(" + producer + b")>>", b"<</Type/Catalog" + catalog + b">>",
        font, FONT.replace(DANGLING, b"/FontDescriptor 7 0 R"), None,
        b"<</Length %d>>\nstream\n" % len(stream) + stream + b"endstream",
        b"<</Type/FontDescriptor/FontName/Example>>",
    ]
    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    rows = [b"0000000005 65535 f \n"]
    for i, obj in enumerate(objects, 1):
        if obj is None:
            rows.append(b"0000000000 00001 f \n")
            continue
        rows.append(b"%010d 00000 n \n" % len(pdf))
        pdf.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    start = len(pdf)
    pdf.extend(b"xref\n0 8\n" + b"".join(rows))
    pdf.extend(b"trailer\n<</Info 1 0 R/Root 2 0 R/Size 8" + trailer + b">>\nstartxref\n%d\n%%%%EOF\n" % start)
    return bytes(pdf)


class CalibrePdfTests(unittest.TestCase):
    def export(self, data):
        def convert(source, output, *args, **kwargs):
            Path(output).write_bytes(data)
            return True

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "book.html")
            source.write_text("<p>中文</p>", encoding="utf-8")
            dest = Path(tmp, "book.pdf")
            argv = ["calibre_html_publish.py", str(source), "-o", str(dest), "--calibre", "ebook-convert"]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(publish, "convert_html_with_calibre", side_effect=convert):
                publish.main()
            return dest.read_bytes()

    def test_removes_only_the_free_descriptor_and_preserves_offsets_and_streams(self):
        before = example()
        expected = before.replace(DANGLING, b" " * len(DANGLING), 1)
        self.assertEqual(self.export(before), expected)
        self.assertEqual(self.export(expected), expected)

    def test_a_damaged_offset_must_not_turn_stream_bytes_into_an_object(self):
        pdf = example()
        real, embedded = pdf.index(b"3 0 obj"), pdf.rindex(b"3 0 obj")
        bad = pdf.replace(b"%010d 00000 n" % real, b"%010d 00000 n" % embedded)
        self.assertEqual(self.export(bad), bad)

    def test_leaves_unsupported_or_ambiguous_pdfs_untouched(self):
        cases = [
            example(font=FONT.replace(b"/Type3/", b"/Type1/")),
            example(font=FONT.replace(b"5 0 R", b"9 0 R")),
            example(producer=b"other"),
            example(catalog=b"/MarkInfo<</Marked true>>"),
            example(trailer=b"/Prev 123"),
            example(trailer=b"/Encrypt 9 0 R"),
            example(trailer=b"/XRefStm 567"),
            example().replace(b"xref\n0 8", b"xref\n1 8"),
            example().replace(b"00001 f", b"00001 n"),
            example()[:-9],
        ]
        for i, pdf in enumerate(cases):
            with self.subTest(case=i):
                self.assertEqual(self.export(pdf), pdf)
