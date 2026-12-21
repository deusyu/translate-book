import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from compat import enter_context

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import convert
import manifest
import merge_and_build
import run_state
from sections import CATEGORIES


_BOOK = "\n\n".join((
    "---\ntitle: On the Shore\nauthor: Kai Lee\n---",
    "![Cover](art/front.png)",
    "# On the Shore",
    "## Copyright", "© Shore Press",
    "## 目录", "春……1\n夏……5\n秋……9",
    "## Preface", "A map for the reader.", "![Map](art/map.png)",
    "## Chapter 1", "The tide rose.",
    "## 致谢", "感谢船员。",
    "## Index", "Tides, 8–10",
))


class PdfParserPreservationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.book = self.root / "shore.PDF"
        self.book.write_bytes(b"%PDF-1.4\nbook")
        self.request = self.root / convert.REQUEST_FILE_NAME
        self.temp = self.root / "shore_temp"
        self.markdown = _BOOK
        self.map = b"map"
        self.which = enter_context(self, mock.patch.object(convert.shutil, "which", return_value="parser"))
        self.parse = enter_context(self, mock.patch.object(convert, "_parse", side_effect=self.emit))
        calibre = enter_context(self, mock.patch.object(convert, "require_calibre",
                                                        side_effect=AssertionError("Unexpected Calibre call")))
        self.addCleanup(calibre.assert_not_called)

    def emit(self, parser, executable, pdf, parsed):
        self.assertNotEqual(Path(pdf), self.book)
        self.assertEqual(Path(pdf).read_bytes(), self.book.read_bytes())
        output = Path(parsed) / "nested" / "shore.md"
        (output.parent / "art").mkdir(parents=True)
        (output.parent / "art/front.png").write_bytes(b"cover")
        (output.parent / "art/map.png").write_bytes(self.map)
        output.write_text(self.markdown, encoding="utf-8")
        return str(output)

    def convert(self, parser="docling", categories=CATEGORIES, *, success=True):
        fields = dict(input=str(self.book), temp_root=str(self.root), parser=parser,
                      bilingual=True, preserve_sections=list(categories))
        self.request.write_text(json.dumps(fields), encoding="utf-8")
        with mock.patch.object(sys, "argv", ["convert.py", "--request", str(self.request)]), \
                contextlib.redirect_stdout(io.StringIO()) as log:
            try:
                convert.main()
            except SystemExit as exc:
                self.assertFalse(success, log.getvalue())
                self.assertNotEqual(exc.code, 0)
            else:
                self.assertTrue(success, log.getvalue())
        self.assertEqual(self.request.exists(), not success)
        return log.getvalue()

    def snapshot(self):
        return {p: p.read_bytes() for p in self.temp.rglob("*") if p.is_file()}

    def test_parser_request_keeps_seven_sections_and_merges_the_body_in_order(self):
        self.convert()
        stored = convert.load_stored_request(str(self.temp))
        self.assertEqual(stored["parser"], "docling")
        self.assertEqual(stored["preserve_sections"], list(CATEGORIES))
        self.assertTrue(stored["bilingual"])
        identity = json.loads((self.temp / convert.SOURCE_FINGERPRINT_FILE).read_bytes())
        self.assertEqual((identity["version"], identity["parser"]), (7, "docling"))
        self.assertFalse((self.temp / "parsed").exists())
        self.assertEqual((self.temp / "images/front.png").read_bytes(), b"cover")
        self.assertEqual((self.temp / "images/map.png").read_bytes(), self.map)
        plan = run_state.plan(str(self.temp), retranslate_untracked=True)
        kept = manifest.load_manifest(str(self.temp))["preservation"]["chunks"]
        self.assertEqual([kept[k]["category"] for k in plan["preserved_chunk_ids"]], list(CATEGORIES))
        body, = plan["translation_chunk_ids"]
        chunk = (self.temp / (body + ".md")).read_text(encoding="utf-8")
        self.assertIn("<!-- tb:", chunk)
        self.assertIn("The tide rose.", chunk)
        translated = chunk.replace("Chapter 1", "第一章").replace("The tide rose.", "潮水涨了。")
        (self.temp / ("output_" + body + ".md")).write_text(translated, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertTrue(merge_and_build.merge_markdown_files(str(self.temp)), log.getvalue())
        merged = (self.temp / "output.md").read_text(encoding="utf-8")
        self.assertNotIn("The tide rose.", merged)
        self.assertNotIn("<!-- tb:", merged)
        phrases = ("images/front.png", "On the Shore", "Shore Press", "秋……9",
                   "images/map.png", "潮水涨了。", "感谢船员。", "Tides, 8–10")
        offsets = [merged.index(phrase) for phrase in phrases]
        self.assertEqual(offsets, sorted(offsets))

    def test_ambiguous_parser_output_stays_in_the_translation_queue(self):
        self.markdown = ("# Contents\n\nWe counted 3\nWe saw 4\nWe caught 5\n\n"
                         "# Preface\n\nOpening.\n\n## Chapter 1\n\nStory.\n\n# Index\n\nSee section 3.2")
        self.convert("marker")
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))
        plan = run_state.plan(str(self.temp))
        queued = "".join((self.temp / (k + ".md")).read_text(encoding="utf-8")
                         for k in plan["translation_chunk_ids"])
        for text in ("We saw 4", "Opening.", "Story.", "See section 3.2"):
            self.assertIn(text, queued)

    def test_warm_resume_restores_copies_without_the_parser(self):
        self.convert("mineru", ["preface"])
        before = self.snapshot()
        copy, = self.temp.glob("output_chunk*.md")
        copy.unlink()
        self.which.return_value = None
        self.convert("mineru", ["preface"])
        self.parse.assert_called_once()
        self.assertEqual(self.snapshot(), before)

    def test_parser_with_only_scans_and_placeholders_needs_ocr(self):
        self.markdown = "![Cover](art/front.png)\n\n<!-- image -->\n\n1\n\n<img src='art/map.png'>"
        self.assertIn("OCR", self.convert(success=False))
        self.assertEqual(set(self.root.iterdir()), {self.book, self.request})

    def test_flattened_chapters_in_parser_prose_are_not_preserved(self):
        self.markdown = ("# 扉页\n\n书名\n\n**第一章**\n\n故事。\n\n"
                         "# Preface\n\nOpening.\n\n**Chapter 1**\n\nStory.\n\n# Next\n\nEnd.")
        self.convert()
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))

    def test_parser_preview_excludes_suspect_prose_and_keeps_the_printed_contents(self):
        self.markdown = ("# Contents\n\nOne . . . 1\nTwo . . . 2\nThree . . . 3\n\n"
                         "# Preface\n\nOpening.\n\nIntroduction\n\nBody text.\n\n"
                         "# Chapter II\n\nNext.\n\n# 致谢\n\n感谢帮助。\n\n后记\n\n故事。")
        log = self.convert(categories=["contents", "preface", "acknowledgments"])
        self.assertIn("preface: no reliable match", log)
        self.assertIn("acknowledgments: no reliable match", log)
        preview, = [line for line in log.splitlines() if " characters)" in line]
        self.assertIn("contents chunk0001", preview)
        self.assertIn("Contents", preview)
        self.assertIn(". . . 3", preview)
        kept, = self.temp.glob("output_chunk*.md")
        self.assertIn("Two . . . 2", kept.read_text())
        pending = run_state.plan(str(self.temp))["translation_chunk_ids"]
        text = "".join((self.temp / (key + ".md")).read_text() for key in pending)
        for phrase in ("Opening.", "Introduction", "Body text.", "后记", "故事。"):
            self.assertIn(phrase, text)

    def test_plain_headings_and_glued_chapters_do_not_enter_preserved_copies(self):
        self.markdown = ("# 扉页\n\n星星\n\n译者序\n\n献给读者。\n\n"
                         "# Copyright\n\n© Shore Press\n\nISBN 9780306406157\n\n"
                         "# Preface\n\nOne winter night. The Beginning The boy looked up.\n\n"
                         "# Chapter II\n\nNext.\n\n# 致谢\n\n十分感谢。序幕故事开始了。")
        self.convert()
        plan = run_state.plan(str(self.temp))
        kept, = plan["preserved_chunk_ids"]
        copy = (self.temp / ("output_" + kept + ".md")).read_text()
        self.assertIn("ISBN 9780306406157", copy)
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        for phrase in ("译者序", "献给读者。", "The boy looked up.", "序幕故事开始了。"):
            self.assertIn(phrase, pending)
            self.assertNotIn(phrase, copy)

    def test_parser_keeps_the_yaml_title_and_credits_but_queues_a_note_and_chapter(self):
        self.markdown = ("---\ntitle: The Beginning\n---\n\n# Title Page\n\nThe Beginning\n\nA novel.\n\n"
                         "# Copyright\n\nText copyright Rowan Lee\n\nIllustrations copyright A. Doe.\n\n"
                         "# Imprint\n\nAll rights reserved.\n\nA Note on the Text\n\nEdited by A. Lee.\n\n"
                         "# Preface\n\nOne winter night… The Beginning The boy looked up.\n\n"
                         "# Chapter II\n\nNext.")
        self.convert()
        plan = run_state.plan(str(self.temp))
        title, credits = plan["preserved_chunk_ids"]
        self.assertIn("A novel.", (self.temp / ("output_" + title + ".md")).read_text())
        self.assertIn("Illustrations copyright A. Doe.", (self.temp / ("output_" + credits + ".md")).read_text())
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        self.assertIn("A Note on the Text", pending)
        self.assertIn("The boy looked up.", pending)

    def test_parser_distinguishes_publication_data_and_foreword_mentions_from_body_text(self):
        self.markdown = ("---\ntitle: Dedication\n---\n\n# Title Page\n\nDedication\n\nA novel by 林一.\n\n"
                         "# Copyright\n\nText © Rowan Lee 2020\n\nIllustrations © A. Doe.\n\n"
                         "# Imprint\n\nReprinted 2021\n\nNames: For my parents.\n\n"
                         "# Preface\n\nThanks to all. Foreword writers deserve credit too.\n\n"
                         "# Chapter II\n\nNext.\n\n# 致谢\n\n感谢。序。故事开始了。")
        self.convert()
        plan = run_state.plan(str(self.temp))
        kept = "".join((self.temp / ("output_" + k + ".md")).read_text() for k in plan["preserved_chunk_ids"])
        pending = "".join((self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"])
        for phrase in ("A novel by 林一.", "Illustrations © A. Doe.", "Foreword writers deserve credit"):
            self.assertIn(phrase, kept)
            self.assertNotIn(phrase, pending)
        for phrase in ("Names: For my parents.", "感谢。序。故事开始了。"):
            self.assertIn(phrase, pending)
            self.assertNotIn(phrase, kept)

    def test_damaged_parser_identity_cannot_be_merged(self):
        self.convert()
        path = self.temp / convert.SOURCE_FINGERPRINT_FILE
        record = json.loads(path.read_bytes())
        for parser in (None, "marker", "unknown"):
            path.write_text(json.dumps(dict(record, parser=parser)))
            with self.subTest(parser=parser), self.assertRaises(ValueError):
                manifest.validate_for_merge(str(self.temp))

    def test_preserved_section_cannot_lose_an_image_with_the_parser_directory(self):
        self.markdown = _BOOK.replace("art/map.png", "art/missing.png")
        self.assertIn("Missing local image", self.convert(success=False))
        self.assertEqual(set(self.root.iterdir()), {self.book, self.request})

    def test_switching_parser_or_translation_mode_leaves_the_cache_alone(self):
        self.convert()
        body, = run_state.plan(str(self.temp))["translation_chunk_ids"]
        (self.temp / ("output_" + body + ".md")).write_bytes(b"Work in progress")
        before = self.snapshot()
        self.convert("marker", success=False)
        self.convert(parser=None, success=False)
        self.convert(categories=[], success=False)
        self.parse.assert_called_once()
        self.assertEqual(self.snapshot(), before)

    def test_selection_cannot_adopt_an_earlier_full_parser_translation(self):
        self.convert(categories=[])
        self.assertNotIn("preservation", manifest.load_manifest(str(self.temp)))
        (self.temp / "output_chunk0001.md").write_bytes(b"Existing translation")
        before = self.snapshot()
        self.convert(success=False)
        self.parse.assert_called_once()
        self.assertEqual(self.snapshot(), before)

    def test_rebuild_after_cleanup_verifies_parser_text_and_preserved_images(self):
        self.convert()
        original = self.snapshot()
        with contextlib.redirect_stdout(io.StringIO()):
            merge_and_build.cleanup_intermediate_files(str(self.temp))
        (self.temp / "images/map.png").unlink()
        before = self.snapshot()
        self.markdown = _BOOK.replace("The tide rose.", "The tide fell.")
        self.convert(success=False)
        self.assertEqual(self.snapshot(), before)
        self.markdown = _BOOK
        self.map = b"different map"
        self.convert(success=False)
        self.assertEqual(self.snapshot(), before)
        self.map = b"map"
        self.convert()
        self.assertEqual(self.snapshot(), original)

    def test_parser_failure_keeps_request_and_discards_partial_output(self):
        def fail_after_writing(*args):
            self.emit(*args)
            return None

        self.parse.side_effect = fail_after_writing
        self.convert(success=False)
        self.parse.assert_called_once()
        self.assertEqual(set(self.root.iterdir()), {self.book, self.request})
