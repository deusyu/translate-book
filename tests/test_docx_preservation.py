import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree as ET

from compat import enter_context

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import chunk_context
import convert
import docx_input
import figure_text
import glossary
import manifest
import merge_and_build
import run_state

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOC = "word/document.xml"
STYLES = (f'<w:styles xmlns:w="{W}"><w:style w:styleId="custom">'
          '<w:name w:val="Title"/></w:style></w:styles>')


def document(encoding="utf-8"):
    return (f'<w:document xmlns:w="{W}" xmlns:x="urn:demo"><w:body>'
            '<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'r:embed="rId1"/></w:drawing><w:br w:type="page"/></w:r></w:p>'
            '<!-- boundary --><w:p><w:pPr><w:pStyle w:val="custom"/></w:pPr>'
            '<w:r><w:t>Waterbirds</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr><w:r><w:t>第一章 春</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>The story begins.</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="Index1"/></w:pPr><w:r><w:t>Marsh, 23</w:t></w:r></w:p>'
            '</w:body></w:document>').encode(encoding)


def write_docx(path, xml):
    with zipfile.ZipFile(path, "w") as book:
        book.writestr(DOC, xml)
        book.writestr("word/styles.xml", STYLES)
        book.writestr("word/media/photo.png", b"picture")


class DocxInputTests(unittest.TestCase):
    def test_mark_only_the_copy_without_rewriting_other_xml_or_media(self):
        for encoding in ("utf-8", "utf-16"):
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / "book.docx"
                output = Path(tmp) / "marked.docx"
                xml = document(encoding)
                write_docx(source, xml)
                saved = source.read_bytes()
                path, (nonce, spans) = docx_input.marked_copy(source, output, ["titlepage", "index"])
                self.assertEqual(path, output)
                self.assertEqual(source.read_bytes(), saved)
                self.assertEqual([s[:3] for s in spans], [(1, 2, "titlepage"), (4, 5, "index")])
                with zipfile.ZipFile(path) as book:
                    self.assertEqual(book.read("word/media/photo.png"), b"picture")
                    self.assertEqual(book.read("word/styles.xml"), STYLES.encode())
                    data = book.read(DOC)
                words = [el.text for el in ET.fromstring(data).iter(f"{{{W}}}t")]
                self.assertEqual(words, [nonce + "0X", "Waterbirds", nonce + "1X", "第一章 春",
                                         "The story begins.", nonce + "2X", "Marsh, 23", nonce + "3X"])
                self.assertIn('xmlns:x="urn:demo"', data.decode(encoding))
                self.assertIn("<!-- boundary -->", data.decode(encoding))

    def test_no_match_passes_the_verified_copy_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "book.docx", Path(tmp) / "selected.docx"
            write_docx(source, document())
            self.assertEqual(docx_input.marked_copy(source, target, ["preface"]), (source, None))
            self.assertFalse(target.exists())

    def test_invalid_archives_do_not_fall_back_to_full_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "book.docx", Path(tmp) / "selected.docx"
            for payload in (None, b"<invalid", b"<document/>"):
                if payload is None:
                    source.write_bytes(b"not a zip")
                else:
                    write_docx(source, payload)
                with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "DOCX"):
                    docx_input.marked_copy(source, target, ["contents"])
                self.assertFalse(target.exists())

    def test_strict_ooxml_gives_a_specific_recovery_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "book.docx", Path(tmp) / "selected.docx"
            strict = b"http://purl.oclc.org/ooxml/wordprocessingml/main"
            write_docx(source, document().replace(W.encode(), strict))
            with self.assertRaisesRegex(ValueError, "Strict OOXML.*Word Document"):
                docx_input.marked_copy(source, target, ["contents"])
            self.assertFalse(target.exists())


@process_guard.needs("pandoc")
class DocxConversionTests(unittest.TestCase):
    """Substitute only Calibre. Read the actual marked Word paragraphs into HTMLZ."""

    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.source = self.root / "book.DOCX"
        write_docx(self.source, document())
        self.original = self.source.read_bytes()
        self.temp = self.root / "book_temp"
        self.categories = ["cover", "titlepage", "contents", "index"]
        self.alter = lambda text: text
        self.calls = []
        enter_context(self, process_guard.library_processes("pandoc"))
        enter_context(self, mock.patch.object(convert, "find_calibre_convert", return_value="ebook-convert"))
        enter_context(self, mock.patch.object(convert, "run_tree", side_effect=self.calibre))

    def calibre(self, cmd, timeout):
        self.calls.append(cmd)
        with zipfile.ZipFile(cmd[1]) as book:
            body = ET.fromstring(book.read(DOC)).find(f"{{{W}}}body")
        paragraphs = []
        for p in body:
            text = "".join(p.itertext())
            if p.find(".//{*}drawing") is not None:
                text = '<img src="images/photo.png" alt="cover"/>'
            paragraphs.append("<p>" + text + "</p>")
        with zipfile.ZipFile(cmd[2], "w") as htmlz:
            htmlz.writestr("index.html", "<html><body>" + self.alter("".join(paragraphs)) + "</body></html>")
            htmlz.writestr("images/photo.png", b"picture")
        return SimpleNamespace(returncode=0)

    def convert(self, *options, success=True, request=False):
        args = [str(self.source), "--temp-root", str(self.root), "--bilingual",
                "--preserve-sections", *self.categories, *options]
        if request:
            path = self.root / convert.REQUEST_FILE_NAME
            path.write_text(json.dumps(dict(input=str(self.source), temp_root=str(self.root), bilingual=True,
                                            preserve_sections=self.categories[::-1])))
            args = ["--request", str(path)]
        with mock.patch.object(sys, "argv", ["convert.py", *args]), contextlib.redirect_stdout(io.StringIO()) as log:
            try:
                convert.main()
            except SystemExit as exc:
                self.assertFalse(success, log.getvalue())
                self.assertNotEqual(exc.code, 0)
            else:
                self.assertTrue(success, log.getvalue())
        self.assertEqual(self.original, self.source.read_bytes())
        return log.getvalue()

    def test_request_selects_only_the_named_material_through_merge(self):
        self.assertIn("DOCX selection: 1 to translate, 4 preserved", self.convert(request=True))
        self.assertEqual(convert.load_stored_request(str(self.temp))["preserve_sections"], self.categories)
        self.assertIn("--docx-no-cover", self.calls[0])
        self.assertFalse(Path(self.calls[0][1]).exists())
        self.assertFalse((self.temp / "input.html").exists())
        self.assertEqual((self.temp / "images/photo.png").read_bytes(), b"picture")
        plan = run_state.plan(str(self.temp), retranslate_untracked=True)
        self.assertEqual(plan["translation_chunk_ids"], ["chunk0004"])
        self.assertEqual(plan["preserved_chunk_ids"], ["chunk0001", "chunk0002", "chunk0003", "chunk0005"])
        for cid in plan["preserved_chunk_ids"]:
            src = (self.temp / (cid + ".md")).read_bytes()
            self.assertEqual(src, (self.temp / ("output_" + cid + ".md")).read_bytes())
            self.assertNotIn(b"TBSECTION", src)
        self.assertNotIn("photo.png", str(figure_text.plan(str(self.temp))))
        context = chunk_context.get_neighbor_context(str(self.temp), "chunk0004.md")
        self.assertIsNone(context["prev_chunk"])
        self.assertIsNone(context["next_chunk"])
        terms = self.temp / "glossary.json"
        terms.write_text(json.dumps({"version": 1, "terms": [{"source": "Waterbirds", "target": "水鸟"}]}))
        glossary.count_frequencies(str(terms), str(self.temp))
        self.assertEqual(json.loads(terms.read_text())["terms"][0]["frequency"], 0)
        src = (self.temp / "chunk0004.md").read_text()
        self.assertIn("<!-- tb:", src)
        (self.temp / "output_chunk0004.md").write_text(src.replace("The story begins.", "故事开始。"))
        self.assertTrue(manifest.validate_for_merge(str(self.temp))[0])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(merge_and_build.merge_markdown_files(str(self.temp)))
        merged = (self.temp / "output.md").read_text()
        phrases = ["photo.png", "Waterbirds", "第一章 春", "故事开始。", "Marsh, 23"]
        offsets = [merged.index(text) for text in phrases]
        self.assertEqual(offsets, sorted(offsets))
        self.assertNotIn("TBSECTION", merged)
        self.assertNotIn("<!-- tb:", merged)

    def test_partial_selection_and_missing_category_keep_the_rest_translatable(self):
        self.categories = ["titlepage", "preface"]
        self.assertIn("preface: no reliable match", self.convert())
        plan = run_state.plan(str(self.temp))
        self.assertEqual(len(plan["preserved_chunk_ids"]), 1)
        pending = "".join((self.temp / (k + ".md")).read_text() for k in plan["translation_chunk_ids"])
        self.assertNotIn("Waterbirds", pending)
        for phrase in ("photo.png", "第一章 春", "The story begins.", "Marsh, 23"):
            self.assertIn(phrase, pending)

    def test_no_match_reports_it_and_copies_nothing(self):
        self.categories = ["acknowledgments"]
        self.assertIn("acknowledgments: no reliable match", self.convert())
        self.assertIn("--docx-no-cover", self.calls[0])
        self.assertIn("images/photo.png", (self.temp / "input.md").read_text())
        self.assertFalse(any(self.temp.glob("output_chunk*.md")))
        self.assertIn("The story begins.", (self.temp / "input.md").read_text())
        self.assertIn("different DOCX selection", self.convert("--chunk-size", "900", success=False))

    def test_ambiguous_page_warning_survives_a_second_match_and_resume(self):
        xml = (f'<w:document xmlns:w="{W}"><w:body>'
               '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Preface</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>One.</w:t><w:br w:type="page"/></w:r></w:p>'
               '<w:p><w:r><w:t>Two.</w:t></w:r></w:p>'
               '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>序言</w:t></w:r></w:p>'
               '<w:p><w:pPr><w:sectPr/></w:pPr><w:r><w:t>本篇保留。</w:t></w:r></w:p>'
               '<w:p><w:r><w:t>Story.</w:t></w:r></w:p><w:sectPr/></w:body></w:document>')
        write_docx(self.source, xml.encode())
        self.original = self.source.read_bytes()
        self.categories = ["preface"]
        for log in (self.convert(), self.convert()):
            self.assertIn("preface: ambiguous page break", log)
            self.assertIn("preface: chunk0002", log)
        self.assertEqual(len(self.calls), 1)
        plan = run_state.plan(str(self.temp))
        self.assertEqual(plan["preserved_chunk_ids"], ["chunk0002"])
        kept = (self.temp / "output_chunk0002.md").read_text()
        self.assertIn("本篇保留。", kept)
        pending = "".join((self.temp / (k + ".md")).read_text() for k in plan["translation_chunk_ids"])
        for phrase in ("Preface", "One.", "Two.", "Story."):
            self.assertIn(phrase, pending)
            self.assertNotIn(phrase, kept)

    def test_previous_docx_rules_cannot_resume_or_merge(self):
        self.convert()
        path = self.temp / convert.SOURCE_FINGERPRINT_FILE
        record = json.loads(path.read_text())
        self.assertEqual(record["section_rules"], 2)
        path.write_text(json.dumps(dict(record, section_rules=1)))
        before = {p: p.read_bytes() for p in self.temp.iterdir() if p.is_file()}
        self.assertIn("different DOCX selection", self.convert(success=False))
        with self.assertRaisesRegex(ValueError, "DOCX section rule version"):
            manifest.validate_for_merge(str(self.temp))
        self.assertEqual(before, {p: p.read_bytes() for p in self.temp.iterdir() if p.is_file()})
        self.assertEqual(len(self.calls), 1)

    def test_page_removal_flags_cannot_change_a_selection(self):
        for option in ("--strip-page-numbers", "--detect-page-numbers"):
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()) as err:
                self.convert(option, success=False)
                self.assertIn("page-number removal", err.getvalue())
        self.assertFalse(self.calls)
        self.assertFalse(self.temp.exists())

    def test_warm_resume_restores_a_copy_and_does_not_rerun_calibre(self):
        self.convert()
        copy = self.temp / "output_chunk0002.md"
        saved = copy.read_bytes()
        copy.unlink()
        self.convert()
        self.assertEqual(copy.read_bytes(), saved)
        copy.write_text("Edited")
        self.assertIn("Conflicting preserved original", self.convert(success=False))
        self.assertEqual(copy.read_text(), "Edited")
        copy.write_bytes(saved)
        (self.temp / "chunk0002.md").write_text("Changed")
        self.assertIn("Changed preserved source", self.convert(success=False))
        self.assertEqual(len(self.calls), 1)

    def test_cover_check_restores_missing_image_but_never_replaces_changes_or_links(self):
        self.convert()
        cover = self.temp / "images/photo.png"
        cover.unlink()
        with self.assertRaisesRegex(ValueError, "cover"):
            manifest.validate_for_merge(str(self.temp))
        self.convert()
        self.assertEqual(cover.read_bytes(), b"picture")
        self.assertEqual(len(self.calls), 2)
        cover.write_bytes(b"edited")
        self.assertIn("cover", self.convert(success=False))
        self.assertEqual(cover.read_bytes(), b"edited")
        cover.unlink()
        cover.symlink_to(self.source)
        self.assertIn("cover", self.convert(success=False))
        self.assertTrue(cover.is_symlink())
        with self.assertRaisesRegex(ValueError, "cover"):
            manifest.validate_for_merge(str(self.temp))

    def test_a_missing_cover_after_cleanup_is_restored_into_an_existing_directory(self):
        self.convert()
        for p in self.temp.glob("*.md"):
            p.unlink()
        images = self.temp / "images"
        (images / "photo.png").unlink()
        (images / "custom.png").write_bytes(b"mine")
        self.convert()
        self.assertEqual((images / "photo.png").read_bytes(), b"picture")
        self.assertEqual((images / "custom.png").read_bytes(), b"mine")

    def test_cleanup_rebuild_requires_the_same_plan_and_markdown(self):
        self.convert()
        files = list(self.temp.glob("*.md"))
        before = {p: p.read_bytes() for p in files}
        plan = (self.temp / "manifest.json").read_bytes()
        for p in files:
            p.unlink()
        self.alter = lambda html: html.replace("Waterbirds", "Changed")
        self.assertIn("Rebuilt DOCX selection differs", self.convert(success=False))
        self.assertFalse(any(self.temp.glob("*.md")))
        self.alter = lambda html: html
        self.convert()
        self.assertEqual(before, {p: p.read_bytes() for p in files})
        self.assertEqual(plan, (self.temp / "manifest.json").read_bytes())

    def test_broken_marker_sequence_never_publishes_a_partial_split(self):
        self.alter = lambda html: html.replace("TBSECTION", "lost", 1)
        self.assertIn("DOCX section markers", self.convert(success=False))
        self.assertFalse((self.temp / "manifest.json").exists())
        self.assertFalse(any(self.temp.glob("*.md")))
