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

from compat import enter_context

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import chunk_context
import convert
import figure_text
import glossary
import manifest
import merge_and_build
import run_state
from sections import CATEGORIES


# Calibre can reflow a printed heading into a paragraph, sometimes with the
# first sentence on the same line. Its page anchors disappear in Markdown.
BODY = """
<p id="calibre_link-1"><img src="images/cover.jpg" alt=""/></p>
<p id="calibre_link-2"><span><b>The River Lantern</b></span> <span>Rowan Lee</span></p>
<div class="calibre6"></div>
<p id="calibre_link-3"><b>Copyright</b></p>
<p>All rights reserved.</p><p>3</p>
<h2 id="calibre_link-4">Contents</h2>
<p>Spring ...... 6</p><p>Summer ...... 7</p><p>Winter ...... 8</p><p>4</p>
<p id="calibre_link-5"><span><b>Preface</b></span></p>
<p>The old landing.</p><p><img src="images/map.jpg"/></p><p>5</p>
<h2 id="calibre_link-6">Chapter 1</h2>
<p>A lantern rose.</p><p><img src="images/boat.jpg"/></p><p>6</p>
<p id="calibre_link-7"><span><b>Acknowledgments</b></span> Thanks to the crew.</p><p>7</p>
<p id="calibre_link-8"><b>Index</b></p>
<p>Ferry, 6</p><p>Lantern, 8</p><p>8</p>
"""


class PdfPreviewTests(unittest.TestCase):
    def test_preview_is_bounded_and_hides_markup_and_control_characters(self):
        text = ("<!-- tb:0001.001 -->\n# Foreword\n\n"
                "Look\x1b\u202e here. ![Map](images/private.jpg)\n"
                '<img src="images/other.jpg"> [last](https://private.example)')
        preview = convert._pdf_excerpt(text)
        self.assertIn("Foreword", preview)
        self.assertIn("last", preview)
        self.assertIn(f"{len('Foreword Look here. last')} characters", preview)
        for hidden in ("tb:", "\x1b", "\u202e", "\n", "images/", "private", "<img"):
            self.assertNotIn(hidden, preview)
        self.assertNotIn("Tiny", convert._pdf_excerpt("Tiny"))
        self.assertIn("[image]", convert._pdf_excerpt("![](images/cover.png)"))


@process_guard.needs("pandoc")
class PdfConversionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.source = self.root / "river.pdf"
        self.source.write_bytes(b"%PDF-1.4\nriver")
        self.temp = self.root / "river_temp"
        self.body = BODY
        self.title = "The River Lantern"
        self.images = {"cover.jpg": b"cover", "map.jpg": b"map", "boat.jpg": b"boat"}
        enter_context(self, process_guard.library_processes("pandoc"))
        enter_context(self, mock.patch.object(convert, "find_calibre_convert", return_value="ebook-convert"))
        self.calibre = enter_context(self, mock.patch.object(convert, "run_tree", side_effect=self.htmlz))

    def htmlz(self, cmd, timeout):
        with zipfile.ZipFile(cmd[2], "w") as book:
            book.writestr("index.html", f'<html><body><div class="calibre">{self.body}</div></body></html>')
            book.writestr("metadata.opf", '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                          f'<dc:title>{self.title}</dc:title><dc:creator>Rowan Lee</dc:creator></metadata>')
            for name, data in self.images.items():
                book.writestr("images/" + name, b"\xff\xd8" + data)
        return SimpleNamespace(returncode=0)

    def convert(self, *options, sections=CATEGORIES, success=True):
        args = ["convert.py", str(self.source), "--temp-root", str(self.root), "--bilingual", *options]
        if sections:
            args.extend(["--preserve-sections", *sections])
        log = io.StringIO()
        with mock.patch.object(sys, "argv", args), contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            try:
                convert.main()
            except SystemExit as exc:
                self.assertFalse(success, log.getvalue())
                self.assertNotEqual(exc.code, 0)
            else:
                self.assertTrue(success, log.getvalue())
        return log.getvalue()

    def snapshot(self):
        return {p: p.read_bytes() for p in self.temp.rglob("*") if p.is_file()}

    def test_preview_distinguishes_adjacent_prefaces_across_chunks_on_resume(self):
        opening = "We began the long journey at dawn on a cold spring morning."
        middle = "This passage should stay out of the preview."
        ending = "The journey ended where the two rivers meet."
        self.body = (f'<h2>Preface</h2><p>{opening}</p><p>{middle}</p><p>{ending}</p>'
                     '<h2>Foreword</h2><p>These pages record our journey to the sea.</p>'
                     '<h2>Chapter 1</h2><p>Send this to translation.</p>')

        def previews():
            log = self.convert("--chunk-size", "35", sections=["preface"])
            return [line for line in log.splitlines() if " characters)" in line]

        lines = previews()
        self.assertEqual(len(lines), 2)
        self.assertIn("preface chunk0001", lines[0])
        self.assertIn("chunk0004", lines[0])
        self.assertIn(f"({len(' '.join(('Preface', opening, middle, ending)))} characters)", lines[0])
        self.assertIn("Preface We began", lines[0])
        self.assertIn("rivers meet.", lines[0])
        self.assertNotIn(middle, lines[0])
        self.assertIn("preface chunk0005", lines[1])
        self.assertIn("Foreword", lines[1])
        self.assertIn("to the sea.", lines[1])
        self.assertEqual(previews(), lines)
        self.calibre.assert_called_once()

    def test_invalid_pdf_range_starts_block_resume(self):
        self.convert()
        path = self.temp / "manifest.json"
        data = json.loads(path.read_bytes())
        plan = data["preservation"]
        starts = plan.pop("pdf_range_starts")
        for broken in (None, [], "chunk0001", starts[1:], starts[::-1], starts + starts, ["chunk9999"]):
            with self.subTest(starts=broken):
                if broken is not None:
                    plan["pdf_range_starts"] = broken
                path.write_text(json.dumps(data))
                before = self.snapshot()
                self.assertIn("PDF range", self.convert(success=False))
                self.assertEqual(self.snapshot(), before)

    def test_full_run_cannot_adopt_a_selection_with_a_missing_or_replaced_fingerprint(self):
        self.convert()
        path = self.temp / convert.SOURCE_FINGERPRINT_FILE
        path.unlink()
        for replacement in (None, convert.run_identity(str(self.source), "zh")):
            with self.subTest(replacement=replacement):
                if replacement:
                    path.write_text(json.dumps(replacement))
                before = self.snapshot()
                self.convert(sections=[], success=False)
                self.assertEqual(self.snapshot(), before)
        self.calibre.assert_called_once()

    def test_preview_exclusions_and_bilingual_merge(self):
        log = self.convert()
        self.assertIn("PDF selection: 1 to translate, 7 preserved", log)
        directory = str(self.temp)
        plan = run_state.plan(directory, retranslate_untracked=True)
        kept = manifest.load_manifest(directory)["preservation"]["chunks"]
        self.assertEqual([kept[k]["category"] for k in plan["preserved_chunk_ids"]], list(CATEGORIES))
        for name, decision in kept.items():
            self.assertIn(f"{decision['category']}: {name}", log)
            self.assertEqual((self.temp / (name + ".md")).read_bytes(),
                             (self.temp / ("output_" + name + ".md")).read_bytes())
        body, = plan["translation_chunk_ids"]
        context = chunk_context.get_neighbor_context(directory, body + ".md")
        self.assertIsNone(context["prev_chunk"])
        self.assertIsNone(context["next_chunk"])
        figure, = figure_text.plan(directory)["queue"]
        self.assertEqual(figure["paths"], ["images/boat.jpg"])
        terms = self.temp / "glossary.json"
        glossary.save_glossary(str(terms), {"terms": [{"source": "Rowan Lee", "target": "李若安"},
                                                      {"source": "lantern", "target": "灯"}]})
        glossary.count_frequencies(str(terms), directory)
        self.assertEqual([term["frequency"] for term in glossary.load_glossary(str(terms))["terms"]], [0, 1])

        source = (self.temp / (body + ".md")).read_text()
        self.assertIn("<!-- tb:", source)
        translated = source.replace("Chapter 1", "第一章").replace("A lantern rose.", "一盏灯升起。")
        (self.temp / ("output_" + body + ".md")).write_text(translated)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(merge_and_build.merge_markdown_files(directory), output.getvalue())
            status, why = merge_and_build.build_bilingual_page(
                directory, "河灯", merge_and_build.get_lang_config("zh"), source_lang="en")
            self.assertEqual(status, merge_and_build.FORMAT_OK, (why, output.getvalue()))
        merged = (self.temp / "output.md").read_text()
        self.assertNotIn("A lantern rose.", merged)
        self.assertNotIn("<!-- tb:", merged)
        self.assertNotIn("TBSECTION", merged)
        self.assertEqual([s for s in merged.splitlines() if s.isdigit()], list("345678"))
        phrases = ("cover.jpg", "Rowan Lee", "All rights reserved.", "Summer", "map.jpg",
                   "一盏灯升起。", "boat.jpg", "Thanks to the crew.", "Ferry, 6")
        offsets = [merged.index(text) for text in phrases]
        self.assertEqual(offsets, sorted(offsets))
        page = (self.temp / "book_bilingual.html").read_text()
        for text in ("The old landing.", "A lantern rose.", "一盏灯升起。", "Thanks to the crew."):
            self.assertEqual(page.count(text), 1, text)

    def test_reflowed_intro_is_queued_instead_of_copied_with_the_preface(self):
        self.body = ('<h2>Preface</h2><p>One winter night.The Beginning</p>'
                     '<p>At dawn the story began.</p><h2>Chapter 2</h2><p>More.</p>')
        self.assertIn("preface: no reliable match", self.convert(sections=["preface"]))
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))
        pending = run_state.plan(str(self.temp))["translation_chunk_ids"]
        text = "".join((self.temp / (key + ".md")).read_text() for key in pending)
        self.assertIn("One winter night.The Beginning", text)
        self.assertIn("At dawn the story began.", text)

    def test_hidden_sections_stay_queued_alongside_a_real_title_page(self):
        self.title = "The Beginning"
        self.body = ('<p id="page_1">Title Page</p><p>The Beginning</p><p>Rowan Lee</p>'
                     '<p id="page_2">Copyright</p><p>All rights reserved.</p>'
                     '<p>Dedication</p><p>For my parents.</p>'
                     '<p id="page_3"><b>Preface</b> 很久以前。第一章男孩抬头。</p>'
                     '<h2>Chapter 2</h2><p>More.</p>')
        self.convert(sections=["titlepage", "copyright", "preface"])
        plan = run_state.plan(str(self.temp))
        kept, = plan["preserved_chunk_ids"]
        copy = (self.temp / ("output_" + kept + ".md")).read_text()
        self.assertIn("The Beginning", copy)
        self.assertIn("Rowan Lee", copy)
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        for phrase in ("Dedication", "For my parents.", "第一章男孩抬头。"):
            self.assertIn(phrase, pending)
            self.assertNotIn(phrase, copy)

    def test_publication_credits_are_copied_but_run_in_headings_are_queued(self):
        self.title = "Dedication"
        self.body = ('<p id="page_1">Title Page</p><p>Dedication</p><p>A novel by Rowan Lee.</p>'
                     '<p id="page_2">Copyright</p><p>First published in 2020</p><p>Reprinted 2021.</p>'
                     '<p id="page_3"><b>Preface</b> 很久以前……第一章男孩抬头。</p>'
                     '<h2>Chapter II</h2><p>More.</p>'
                     '<h2>Acknowledgments</h2><p>One winter night. Foreword by A. Lee.</p>')
        self.convert()
        plan = run_state.plan(str(self.temp))
        title, imprint = plan["preserved_chunk_ids"]
        self.assertIn("A novel by Rowan Lee.", (self.temp / ("output_" + title + ".md")).read_text())
        self.assertIn("Reprinted 2021.", (self.temp / ("output_" + imprint + ".md")).read_text())
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        self.assertIn("第一章男孩抬头。", pending)
        self.assertIn("Foreword by A. Lee.", pending)

    def test_reprint_prose_and_a_chapter_stay_out_of_the_preserved_copies(self):
        self.title = "Dedication"
        self.body = ('<p id="page_1">Title Page</p><p>Dedication</p><p>a novel by rowan lee.</p>'
                     '<p id="page_2">Copyright</p><p>Reprinted 2021</p><p>Reprinted stories begin here.</p>'
                     '<p id="page_3"><b>Preface</b> One winter night: Chapter One begins.</p>'
                     '<h2>Chapter II</h2><p>More.</p>'
                     '<h2>Acknowledgments</h2><p>Thanks to my editor. Preface and notes were his idea.</p>')
        self.convert()
        plan = run_state.plan(str(self.temp))
        title, thanks = plan["preserved_chunk_ids"]
        self.assertIn("a novel by rowan lee.", (self.temp / ("output_" + title + ".md")).read_text())
        self.assertIn("Preface and notes were his idea.", (self.temp / ("output_" + thanks + ".md")).read_text())
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        self.assertIn("Reprinted stories begin here.", pending)
        self.assertIn("Chapter One begins.", pending)

    def test_partial_selection_keeps_other_sections_and_images_in_the_queue(self):
        self.convert(sections=["contents"])
        plan = run_state.plan(str(self.temp))
        self.assertEqual(len(plan["preserved_chunk_ids"]), 1)
        queued = "".join((self.temp / (name + ".md")).read_text() for name in plan["translation_chunk_ids"])
        self.assertNotIn("Summer", queued)
        for text in ("cover.jpg", "The River Lantern", "All rights reserved.", "map.jpg",
                     "A lantern rose.", "Thanks to the crew.", "Ferry, 6"):
            self.assertIn(text, queued)

    def test_filename_and_plain_paragraphs_do_not_identify_sections(self):
        self.title = "river"
        self.body = ('<p id="calibre_link-1">river</p><h2>Chapter 1</h2>'
                     '<p>Preface</p><p>Translate this.</p><h2>Chapter 2</h2>')
        log = self.convert(sections=["titlepage", "preface"])
        for name in ("titlepage", "preface"):
            self.assertIn(name + ": no reliable match", log)
        self.assertFalse(any(self.temp.glob("output_chunk*.md")))
        self.assertIn("Translate this.", (self.temp / "input.md").read_text())

    def test_scans_without_readable_text_need_ocr_and_leave_no_cache(self):
        self.body = '<p><img src="images/cover.jpg" alt="Cover"></p><p>1</p>'
        self.assertIn("OCR", self.convert(success=False))
        self.assertFalse(self.temp.exists())

    def test_page_number_flags_fail_before_extraction(self):
        for option in ("--strip-page-numbers", "--detect-page-numbers"):
            with self.subTest(option=option):
                self.assertIn("page-number removal", self.convert(option, success=False))
        self.calibre.assert_not_called()
        self.assertFalse(self.temp.exists())

    def test_full_pdf_drops_page_numbers_and_cannot_resume_as_a_selection(self):
        self.convert(sections=[])
        self.assertFalse(any(s.isdigit() for s in (self.temp / "input.md").read_text().splitlines()))
        before = self.snapshot()
        self.convert(success=False)
        self.assertEqual(self.snapshot(), before)
        self.calibre.assert_called_once()

    def test_warm_resume_restores_copies_and_rejects_changed_settings(self):
        self.convert()
        before = self.snapshot()
        next(self.temp.glob("output_chunk*.md")).unlink()
        self.convert()
        self.convert(sections=["index"], success=False)
        self.convert(sections=[], success=False)
        self.assertEqual(self.snapshot(), before)
        self.calibre.assert_called_once()

    def test_cleanup_rebuild_checks_text_selection_and_preserved_images(self):
        self.convert()
        complete = self.snapshot()
        with contextlib.redirect_stdout(io.StringIO()):
            merge_and_build.cleanup_intermediate_files(str(self.temp))
        (self.temp / "images/map.jpg").unlink()
        cleaned = self.snapshot()
        for changes in ({"body": BODY.replace("A lantern rose.", "Changed.")},
                        {"title": "Another book"}, {"images": {**self.images, "map.jpg": b"changed"}}):
            with self.subTest(change=list(changes)), mock.patch.multiple(self, **changes):
                self.convert(success=False)
                self.assertEqual(self.snapshot(), cleaned)
        self.convert()
        self.assertEqual(self.snapshot(), complete)

    def test_edited_preserved_image_blocks_resume_and_merge(self):
        self.convert()
        image = self.temp / "images/map.jpg"
        image.write_bytes(b"edited")
        self.convert(success=False)
        with self.assertRaises(ValueError):
            manifest.validate_for_merge(str(self.temp))
        self.assertEqual(image.read_bytes(), b"edited")
        self.calibre.assert_called_once()
