import process_guard  # noqa: F401  first, so it guards every process the tests below start
import base64
import contextlib
import hashlib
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

import chunk_context
import convert
import figure_text
import glossary
import manifest
import markdown_sections
import merge_and_build
import run_state
from sections import CATEGORIES


_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
                        "AScY42YAAAAASUVORK5CYII=")
_BOOK = """---
title: Coastal Birds
author: Jo Lake
---

![Cover](art/image.png)

# Coastal Birds

## Copyright

© 2026 Auk Press. All rights reserved.

## 目录

- [第一章 春](#spring)
- [第二章 夏](#summer)
- [第三章 秋](#autumn)

## Preface

The fieldwork began on an island.

## 第一章 春 {#spring}

The nests were empty.

## 第二章 夏 {#summer}

A chick hatched.

## 第三章 秋 {#autumn}

The birds flew south.

## 致谢

感谢守塔人。

## Index

- Auks, 12
- Terns, 23
"""


class MarkdownPreservationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.source = self.root / "book.md"
        self.source.write_bytes(_BOOK.replace("\n", "\r\n").encode("utf-8-sig"))
        self.image = self.root / "art/image.png"
        self.image.parent.mkdir()
        self.image.write_bytes(_PNG)
        self.temp = self.root / "book_temp"
        self.cached_image = self.temp / "images/image.png"
        self.fingerprint = self.temp / convert.SOURCE_FINGERPRINT_FILE
        external = mock.Mock(side_effect=AssertionError("Markdown import needs no external tools"))
        enter_context(self, mock.patch.multiple(convert, require_calibre=external,
                                                convert_html_to_markdown=external, run_tree=external))
        self.addCleanup(external.assert_not_called)

    def convert(self, *categories, request=False, size=6000, success=True):
        if request:
            path = self.root / convert.REQUEST_FILE_NAME
            path.write_text(json.dumps(dict(input=str(self.source), temp_root=str(self.root), bilingual=True,
                                            preserve_sections=categories)))
            args = ["--request", str(path)]
        else:
            args = [str(self.source), "--temp-root", str(self.root), "--chunk-size", str(size)]
            if categories:
                args.extend(["--preserve-sections", *categories])
        with mock.patch.object(sys, "argv", ["convert.py", *args]), contextlib.redirect_stdout(io.StringIO()) as log:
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

    def test_blank_cache_retries_only_before_a_selective_split(self):
        self.temp.mkdir()
        identity = convert.run_identity(self.source, "zh", preserve_sections=["preface"])
        self.fingerprint.write_text(json.dumps(identity))
        md = self.temp / "input.md"
        md.write_text(" \t\n")
        self.convert("preface")
        self.assertIn("## Preface", md.read_text())
        manifest = json.loads((self.temp / "manifest.json").read_text())
        self.assertTrue(manifest["preservation"]["chunks"])
        md.write_text("")
        before = self.snapshot()
        self.convert("preface", success=False)
        self.assertEqual(self.snapshot(), before)

    def test_request_preserves_seven_sections_and_merges_translations_in_order(self):
        self.source = self.source.rename(self.root / "book.MARKDOWN")
        original = self.source.read_bytes()
        preview = self.convert(*reversed(CATEGORIES), request=True)
        self.assertIn("Markdown selection: 3 to translate, 7 preserved", preview)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse((self.root / convert.REQUEST_FILE_NAME).exists())
        self.assertEqual(convert.load_stored_request(str(self.temp))["preserve_sections"], list(CATEGORIES))
        self.assertIn("creator=Jo Lake", (self.temp / "config.txt").read_text())
        self.assertNotIn("author:", (self.temp / "input.md").read_text())
        identity = json.loads(self.fingerprint.read_text())
        self.assertEqual((identity["version"], identity["section_rules"]), (6, 2))
        saved = manifest.load_manifest(str(self.temp))["preservation"]
        self.assertEqual(saved["cover_image"], {"name": "image.png", "sha256": hashlib.sha256(_PNG).hexdigest()})
        plan = run_state.plan(str(self.temp), retranslate_untracked=True)
        kept, pending = plan["preserved_chunk_ids"], plan["translation_chunk_ids"]
        self.assertEqual([saved["chunks"][key]["category"] for key in kept], list(CATEGORIES))
        for key in kept:
            self.assertEqual((self.temp / ("output_" + key + ".md")).read_bytes(),
                             (self.temp / (key + ".md")).read_bytes())
        translations = [("The nests were empty.", "鸟巢空空。"), ("A chick hatched.", "幼鸟出壳。"),
                        ("The birds flew south.", "群鸟南飞。")]
        for key, (source, translation) in zip(pending, translations):
            chunk = (self.temp / (key + ".md")).read_text()
            self.assertIn("<!-- tb:", chunk)
            self.assertIn(source, chunk)
            (self.temp / ("output_" + key + ".md")).write_text(chunk.replace(source, translation))
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertTrue(merge_and_build.merge_markdown_files(str(self.temp)), log.getvalue())
        merged = (self.temp / "output.md").read_text()
        phrases = ("images/image.png", "Coastal Birds", "Auk Press", "](#spring)", "fieldwork",
                   "鸟巢空空。", "幼鸟出壳。", "群鸟南飞。", "感谢守塔人。", "Terns, 23")
        offsets = [merged.index(text) for text in phrases]
        self.assertEqual(offsets, sorted(offsets))
        self.assertNotIn("<!-- tb:", merged)

    def test_partial_selection_excludes_preserved_material_from_translation_helpers(self):
        self.convert("cover", "preface")
        plan = run_state.plan(str(self.temp), retranslate_untracked=True)
        self.assertEqual(len(plan["preserved_chunk_ids"]), 2)
        pending = plan["translation_chunk_ids"]
        text = "".join((self.temp / (key + ".md")).read_text() for key in pending)
        self.assertIn("Auk Press", text)
        self.assertNotIn("fieldwork", text)
        figures = figure_text.plan(str(self.temp), min_side=0, min_area=0)
        self.assertFalse(any(figures["counts"].values()))
        first = next(key for key in pending if "nests" in (self.temp / (key + ".md")).read_text())
        context = chunk_context.get_neighbor_context(str(self.temp), first + ".md")
        self.assertIsNone(context["prev_chunk"])
        self.assertIn("hatched", context["next_excerpt"])
        path = self.temp / "glossary.json"
        glossary.save_glossary(path, {"terms": [{"source": "fieldwork", "target": "田野调查"},
                                               {"source": "nests", "target": "鸟巢"}]})
        glossary.count_frequencies(path, self.temp)
        self.assertEqual([t["frequency"] for t in glossary.load_glossary(path)["terms"]], [0, 1])

    def test_selection_cannot_adopt_a_full_translation(self):
        self.convert()
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 2)
        self.assertNotIn("preservation", manifest.load_manifest(str(self.temp)))
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))
        figures = figure_text.plan(str(self.temp), min_side=0, min_area=0)
        self.assertEqual(figures["queue"][0]["paths"], ["images/image.png"])
        before = self.snapshot()
        self.assertIn("different Markdown selection", self.convert("preface", success=False))
        self.assertEqual(self.snapshot(), before)

    def test_mismatched_options_leave_copies_and_translations_untouched(self):
        self.convert("preface")
        pending = run_state.plan(str(self.temp))["translation_chunk_ids"][0]
        (self.temp / ("output_" + pending + ".md")).write_text("Work in progress")
        before = self.snapshot()
        for args, size in (([], 6000), (["contents"], 6000), (["preface"], 2000)):
            self.assertIn("different Markdown selection", self.convert(*args, size=size, success=False))
        self.assertEqual(self.snapshot(), before)

    def test_no_match_leaves_everything_in_the_queue(self):
        self.source.write_text("# Chapter 1\n\nI found a Preface in a book.\n")
        self.assertIn("preface: no reliable match", self.convert("preface"))
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))
        self.assertEqual(run_state.plan(str(self.temp))["translation_chunk_ids"], ["chunk0001"])

    def test_numbered_prose_stays_in_the_queue_on_import_and_resume(self):
        self.source.write_text("# Contents\n\nThe box held 3\nWe counted 4\nThen we left 5\n\n"
                               "# Main\n\nStory.\n\n# Index\n\nSee chapter 3")
        for run in ("import", "resume"):
            with self.subTest(run=run):
                preview = self.convert("contents", "index")
                self.assertIn("contents: no reliable match", preview)
                self.assertIn("index: no reliable match", preview)
                self.assertFalse(list(self.temp.glob("output_chunk*.md")))
                pending = run_state.plan(str(self.temp))["translation_chunk_ids"]
                text = "".join((self.temp / (key + ".md")).read_text() for key in pending)
                self.assertIn("We counted 4", text)
                self.assertIn("See chapter 3", text)

    def test_v1_selection_cannot_be_resumed_or_merged_over_existing_work(self):
        with mock.patch.object(markdown_sections, "RULES_VERSION", 1):
            self.convert("contents", "index")
            plan = run_state.plan(str(self.temp))
            self.assertEqual(len(plan["preserved_chunk_ids"]), 2)
            for key in plan["translation_chunk_ids"]:
                (self.temp / ("output_" + key + ".md")).write_text("Work in progress")
        before = self.snapshot()
        self.assertIn("another directory", self.convert("contents", "index", success=False))
        with self.assertRaisesRegex(ValueError, "Markdown section rule version"):
            manifest.validate_for_merge(str(self.temp))
        self.assertEqual(self.snapshot(), before)

    def test_a_fallback_config_title_is_not_evidence_for_preserving_the_first_chapter(self):
        self.source.write_text("# Rising tide\n\nAt dawn.\n\n# Next\n\nAt noon.")
        self.assertIn("titlepage: no reliable match", self.convert("titlepage"))
        self.assertIn("title=Rising tide", (self.temp / "config.txt").read_text())
        self.assertFalse(list(self.temp.glob("output_chunk*.md")))

    def test_page_number_flags_are_incompatible_and_leave_no_cache(self):
        for flag in ("--detect-page-numbers", "--strip-page-numbers"):
            with self.subTest(flag=flag), contextlib.redirect_stderr(io.StringIO()) as err:
                self.convert("contents", flag, success=False)
                self.assertIn("page-number removal", err.getvalue())
                self.assertFalse(self.temp.exists())

    def test_resume_restores_missing_copies_and_rejects_edits(self):
        self.convert("preface")
        copy, = self.temp.glob("output_chunk*.md")
        expected = copy.read_bytes()
        copy.unlink()
        self.convert("preface")
        self.assertEqual(copy.read_bytes(), expected)
        copy.write_text("Edited")
        self.assertIn("Conflicting preserved original", self.convert("preface", success=False))
        self.assertEqual(copy.read_text(), "Edited")
        with self.assertRaisesRegex(ValueError, "preserved original"):
            manifest.validate_for_merge(str(self.temp))

    def test_cleanup_restores_the_same_bilingual_split_and_preserved_cover(self):
        self.convert(*CATEGORIES, request=True)
        before = self.snapshot()
        with contextlib.redirect_stdout(io.StringIO()):
            merge_and_build.cleanup_intermediate_files(str(self.temp))
        self.assertFalse((self.temp / "input.md").exists())
        self.cached_image.unlink()
        self.convert(*CATEGORIES, request=True)
        self.assertEqual(self.snapshot(), before)

    def test_missing_cover_recovers_but_changed_or_linked_cover_stops_conversion_and_merge(self):
        self.convert("cover")
        self.cached_image.unlink()
        with self.assertRaisesRegex(ValueError, "cover"):
            manifest.validate_for_merge(str(self.temp))
        self.convert("cover")
        self.assertEqual(self.cached_image.read_bytes(), _PNG)
        self.cached_image.write_bytes(b"edited")
        self.convert("cover", success=False)
        self.assertEqual(self.cached_image.read_bytes(), b"edited")
        with self.assertRaisesRegex(ValueError, "cover"):
            manifest.validate_for_merge(str(self.temp))
        self.cached_image.unlink()
        self.cached_image.symlink_to(self.image)
        self.convert("cover", success=False)
        self.assertTrue(self.cached_image.is_symlink())
        with self.assertRaisesRegex(ValueError, "cover"):
            manifest.validate_for_merge(str(self.temp))

    def test_embedded_cover_is_localized_before_selection(self):
        data = base64.b64encode(_PNG).decode("ascii")
        self.source.write_text(_BOOK.replace("art/image.png", "data:image/png;base64," + data))
        self.convert("cover")
        copy, = self.temp.glob("output_chunk*.md")
        self.assertEqual(copy.read_text().strip(), "![Cover](images/embedded-0001.png)")
        self.assertEqual((self.temp / "images/embedded-0001.png").read_bytes(), _PNG)
        self.assertNotIn(data, (self.temp / "input.md").read_text())

    def test_image_in_a_kept_section_is_checked_but_its_body_occurrence_can_still_be_read(self):
        picture = "![Map](art/image.png)"
        self.source.write_text(f"# 前言\n\n{picture}\n\n# 第一章\n\n{picture}\n")
        self.convert("preface")
        plan = manifest.load_manifest(str(self.temp))["preservation"]
        self.assertEqual(plan["markdown_images"], {"image.png": hashlib.sha256(_PNG).hexdigest()})
        self.assertNotIn("cover_image", plan)
        figures = figure_text.plan(str(self.temp), min_side=0, min_area=0)
        self.assertEqual(figures["queue"][0]["chunks"], ["chunk0002.md"])
        self.cached_image.unlink()
        self.convert("preface")
        self.assertEqual(self.cached_image.read_bytes(), _PNG)
        self.cached_image.write_bytes(b"changed map")
        with self.assertRaisesRegex(ValueError, "image"):
            manifest.validate_for_merge(str(self.temp))
        self.convert("preface", success=False)
        self.assertEqual(self.cached_image.read_bytes(), b"changed map")

    def test_rebuild_refuses_different_external_cover_bytes(self):
        self.convert("cover")
        with contextlib.redirect_stdout(io.StringIO()):
            merge_and_build.cleanup_intermediate_files(str(self.temp))
        self.image.write_bytes(b"replaced outside the book")
        before = self.snapshot()
        self.convert("cover", success=False)
        self.assertEqual(self.snapshot(), before)

    def test_multiline_examples_stay_intact_on_both_sides_of_a_boundary(self):
        examples = ["~~~md\n# Index\nTerm, 3\n~~~",
                    "````md\n```\n# Preface\n```\n````",
                    "<div>\n\n# Index\nTerm, 3\n\n</div>"]
        self.source.write_text("# Foreword\n\n" + examples[0] + "\n\n# Chapter 1\n\n" +
                               "\n\n".join(examples[1:]) + "\n\nThe end.")
        self.convert("preface", "index", size=10)
        plan = run_state.plan(str(self.temp))
        for i, example in enumerate(examples):
            ids = plan["preserved_chunk_ids" if i == 0 else "translation_chunk_ids"]
            self.assertTrue(any(example in (self.temp / (cid + ".md")).read_text() for cid in ids), example)

    def test_escaped_and_same_basename_images_are_localized_independently(self):
        self.image.rename(self.root / "art/a b.png")
        (self.root / "a_b.png").write_bytes(b"other")
        self.source.write_text("![Cover](<art/a b.png>)\n\n# Preface\n\n![Map](a_b.png)\n\n# One\n\nStory.")
        self.convert("cover", "preface")
        text = (self.temp / "input.md").read_text()
        self.assertIn("![Cover](images/a_b.png)", text)
        self.assertIn("![Map](images/a_b-2.png)", text)
        self.assertEqual((self.temp / "images/a_b.png").read_bytes(), _PNG)
        self.assertEqual((self.temp / "images/a_b-2.png").read_bytes(), b"other")

    def test_missing_cover_cannot_adopt_an_unrelated_localized_image(self):
        self.source.write_text("![Cover](images/image.png)\n\n# One\n\n![Map](art/image.png)")
        self.assertIn("conflicts with a localized image", self.convert("cover", success=False))
        self.assertFalse((self.temp / "manifest.json").exists())

    def test_selective_markdown_rejects_other_reader_rules_and_invalid_image_paths(self):
        self.convert("preface")
        original = json.loads(self.fingerprint.read_text())
        docx = dict(version=manifest.DOCX_SELECTION, section_rules=manifest.selection_rules(manifest.DOCX_SELECTION))
        for changed in (dict(section_rules=99), docx):
            self.fingerprint.write_text(json.dumps(dict(original, **changed)))
            before = self.snapshot()
            self.convert("preface", success=False)
            self.assertEqual(self.snapshot(), before)
            for check in (manifest.preserved_ids, manifest.validate_for_merge):
                with self.assertRaises(ValueError):
                    check(str(self.temp))
        self.fingerprint.write_text(json.dumps(original))
        data = manifest.load_manifest(str(self.temp))
        for name in ("..", "../book.md", "/image.png", "subdir/map.png", "foo\\bar.png"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "invalid preserved Markdown images"):
                data["preservation"]["markdown_images"] = {name: "ab" * 32}
                manifest.save_manifest(str(self.temp), data)
                manifest.load_manifest(str(self.temp))
