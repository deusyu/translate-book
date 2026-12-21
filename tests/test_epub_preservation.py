import process_guard  # noqa: F401  first, so it guards every process the tests below start
import json
import sys
import tempfile
import unittest
from pathlib import Path

from compat import enter_context

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import convert
import manifest
import run_state


class SelectionRequestTests(unittest.TestCase):
    def test_only_epub_accepts_a_selection(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        for extension in (".pdf", ".docx", ".md", ".markdown", ".EPUB"):
            source = root / ("book" + extension)
            source.write_bytes(b"test")
            request = {"input": str(source)}
            plain = convert._check_request(request)
            self.assertEqual(plain, convert._check_request(dict(request, preserve_sections=[])))
            for bad in (None, "cover", {}, [None], [[]], ["chapter"], ["cover", 3]):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "preserve_sections"):
                    convert._check_request(dict(request, preserve_sections=bad))
            chosen = dict(request, preserve_sections=["index", "cover", "index"])
            if extension == ".EPUB":
                result = convert._check_request(chosen)
                self.assertEqual(result["preserve_sections"], ["cover", "index"])
                self.assertEqual(convert.check_stored_request(result), result)
                for bad in ([], ["cover", "cover"], ["other"], ["index", "cover"]):
                    with self.assertRaises(ValueError):
                        convert.check_stored_request(dict(result, preserve_sections=bad))
            else:
                with self.assertRaisesRegex(ValueError, "EPUB"):
                    convert._check_request(chosen)

    def test_preservation_requires_valid_decisions(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        src = root / "chunk0001.md"
        src.write_text("Page", encoding="utf-8")
        original = manifest.create_manifest(str(root), [src.name], str(src))
        valid = {"version": 1, "categories": ["index"],
                 "chunks": {"chunk0001": {"category": "index", "reason": "type"}}}
        for changes in ({"version": True}, {"categories": "index"}, {"categories": []},
                        {"chunks": {"chunk0001": {}}}, {"chunks": {"chunk0002": valid["chunks"]["chunk0001"]}},
                        {"categories": ["cover"]}, {"extra": True}):
            with self.subTest(changes=changes):
                manifest.save_manifest(str(root), dict(original, preservation=dict(valid, **changes)))
                with self.assertRaisesRegex(ValueError, "preservation"):
                    manifest.load_manifest(str(root))


@process_guard.needs("pandoc")
class EpubPreservationTests(unittest.TestCase):
    """Start with the cached HTML Calibre would have made, so CI needs only Pandoc."""

    def setUp(self):
        self.root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        self.source = self.root / "book.epub"
        self.source.write_bytes(b"Book")
        self.temp = self.root / "book_temp"
        self.temp.mkdir()
        self.fingerprint = self.temp / convert.SOURCE_FINGERPRINT_FILE
        self.cache_selection("copyright", "preface", "index")
        self.html = self.temp / "input.html"
        self.html.write_text('<html><body><section type="imprint">Publisher.</section>'
                             '<section type="epigraph"><p>Keep translating this poem.</p></section>'
                             '<section type="chapter"><h2>Index</h2><p>A town.</p></section>'
                             '<section type="index"><h2>Index</h2><p>Town, 8.</p></section></body></html>')
        self.output = self.temp / "output_chunk0001.md"
        self.original = self.temp / "chunk0001.md"

    def cache_selection(self, *categories):
        self.settings = list(categories)
        identity = convert.run_identity(str(self.source), "zh", None, self.settings)
        self.fingerprint.write_text(json.dumps(identity))

    def convert(self, *args, success=True):
        if not args:
            path = self.root / convert.REQUEST_FILE_NAME
            path.write_text(json.dumps({"input": str(self.source), "bilingual": True,
                                        "preserve_sections": self.settings[::-1]}))
            args = ("--request", path.name)
        result = process_guard.run_script("convert.py", *args, cwd=self.root)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout

    def split_book(self, body, *categories):
        self.cache_selection(*categories)
        self.html.write_text("<html><body>" + body + "</body></html>")
        self.convert()
        plan = run_state.plan(str(self.temp))
        kept = []
        for key in plan["preserved_chunk_ids"]:
            copy = self.temp / ("output_" + key + ".md")
            self.assertEqual(copy.read_bytes(), (self.temp / (key + ".md")).read_bytes())
            kept.append(copy.read_text())
        pending = [(self.temp / (key + ".md")).read_text() for key in plan["translation_chunk_ids"]]
        return "\n".join(kept), "\n".join(pending)

    def test_nested_body_text_is_not_copied_with_the_outer_page(self):
        kept, pending = self.split_book(
            '<section type="titlepage">A standalone title</section>'
            '<section type="titlepage">Title<section type="bodymatter">The story</section></section>'
            '<section type="copyright-page">Rights<section type="afterword">Final thoughts</section></section>'
            '<section type="imprint">Publisher<section type="z3998:poem">Opening verse</section></section>',
            "titlepage", "copyright")
        self.assertIn("A standalone title", kept)
        for text in ("The story", "Final thoughts", "Opening verse"):
            with self.subTest(text=text):
                self.assertIn(text, pending)
                self.assertNotIn(text, kept)

    def test_empty_copyright_anchor_leaves_the_story_translatable(self):
        kept, pending = self.split_book(
            '<section type="copyright-page"><a id="copyright"></a></section><p>The story</p>', "copyright")
        self.assertEqual(kept, "")
        self.assertIn("The story", pending)

    _TITLE_PARAGRAPHS = ('<p type="titlepage">Full title</p><p epub:type="halftitlepage">Short title</p>'
                         '<p>The story</p>')

    def test_selected_title_paragraphs_are_copied_without_the_following_text(self):
        kept, pending = self.split_book(self._TITLE_PARAGRAPHS, "titlepage")
        self.assertIn("Full title", kept)
        self.assertIn("Short title", kept)
        self.assertNotIn("Full title", pending)
        self.assertNotIn("Short title", pending)
        self.assertNotIn("The story", kept)
        self.assertIn("The story", pending)

    def test_unselected_title_paragraphs_are_translated(self):
        kept, pending = self.split_book(self._TITLE_PARAGRAPHS, "copyright")
        self.assertEqual(kept, "")
        self.assertIn("Full title", pending)
        self.assertIn("Short title", pending)

    def test_full_translation_includes_title_paragraphs(self):
        kept, pending = self.split_book(self._TITLE_PARAGRAPHS)
        self.assertEqual(kept, "")
        self.assertIn("Full title", pending)
        self.assertIn("Short title", pending)

    def test_full_translation_keeps_body_and_title_paragraphs_inside_a_title_wrapper(self):
        kept, pending = self.split_book(
            '<section type="titlepage"><section type="bodymatter">The story</section></section>'
            '<section type="halftitlepage"><p type="titlepage">Full title</p></section>'
            '<p>After the title</p>')
        self.assertFalse(kept)
        for text in ("The story", "Full title", "After the title"):
            self.assertEqual(pending.count(text), 1, pending)

    def test_selection_survives_retry_and_real_merge(self):
        preview = self.convert()
        self.assertIn("preface: no reliable match", preview)
        self.assertIn("2 to translate, 2 preserved", preview)
        self.assertEqual(convert.load_stored_request(str(self.temp))["preserve_sections"], self.settings)
        plan = run_state.plan(str(self.temp), retranslate_untracked=True)
        self.assertEqual(plan["preserved_chunk_ids"], ["chunk0001", "chunk0004"])
        self.assertEqual(plan["translation_chunk_ids"], ["chunk0002", "chunk0003"])
        self.assertIn(b"<!-- tb:", self.original.read_bytes())
        self.assertEqual(self.original.read_bytes(), self.output.read_bytes())
        self.output.unlink()
        self.original.unlink()
        self.convert()
        self.assertEqual(self.original.read_bytes(), self.output.read_bytes())
        for key in plan["translation_chunk_ids"]:
            text = (self.temp / (key + ".md")).read_text()
            (self.temp / ("output_" + key + ".md")).write_text(text.replace("A town.", "A city."))
        self.assertTrue(manifest.validate_for_merge(str(self.temp))[0])
        self.convert(self.source, "--preserve-sections", *self.settings)
        self.assertIn("A city.", (self.temp / "output_chunk0003.md").read_text())
        self.assertNotIn("TBSECTION", (self.temp / "input.md").read_text())

    def test_no_selection_or_new_size_cannot_reuse_the_copies(self):
        self.convert()
        for args in [(), ("--preserve-sections", "index"),
                     ("--chunk-size", "3000", "--preserve-sections", *self.settings)]:
            self.assertIn("different EPUB selection", self.convert(self.source, *args, success=False))
        self.assertEqual(self.original.read_bytes(), self.output.read_bytes())

    def test_old_section_rules_cannot_reuse_a_potentially_incorrect_copy(self):
        self.convert()
        old = json.loads(self.fingerprint.read_text())
        old["section_rules"] = 1
        self.fingerprint.write_text(json.dumps(old))
        self.assertIn("rule version", self.convert(success=False))
        with self.assertRaisesRegex(ValueError, "rule version"):
            run_state.plan(str(self.temp))
        with self.assertRaisesRegex(ValueError, "rule version"):
            manifest.validate_for_merge(str(self.temp))
        self.assertEqual(self.original.read_bytes(), self.output.read_bytes())

    def test_rebuild_after_cleanup_requires_the_same_extraction(self):
        self.convert()
        original = self.output.read_bytes()
        for path in self.temp.glob("*.md"):
            path.unlink()
        # Simulate freshly extracted HTML after --cleanup.
        html = self.html.read_text()
        self.html.write_text(html.replace("Town, 8.", "Town, 9."))
        self.assertIn("Rebuilt EPUB selection differs", self.convert(success=False))
        self.assertFalse((self.temp / "input.md").exists())
        self.html.write_text(html)
        self.convert()
        self.assertEqual(self.output.read_bytes(), original)

    def test_no_silent_downgrade_to_full_translation(self):
        self.convert()
        path = self.temp / "manifest.json"
        data = json.loads(path.read_text())
        changed = json.loads(path.read_text())
        del changed["preservation"]["chunks"]["chunk0001"]
        del data["preservation"]
        for invalid in (changed, data, None):
            if invalid is None:
                path.unlink()
            else:
                path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                run_state.plan(str(self.temp))
            with self.assertRaises(ValueError):
                manifest.validate_for_merge(str(self.temp))
            self.convert(success=False)

    def test_conflicts_are_left_alone(self):
        self.convert()
        for p in (self.original, self.output):
            with self.subTest(path=p.name):
                raw = p.read_bytes()
                p.write_bytes(b"manual edit")
                with self.assertRaisesRegex(ValueError, "preserved original"):
                    manifest.validate_for_merge(str(self.temp))
                self.assertIn("preserved", self.convert(success=False))
                self.assertEqual(p.read_bytes(), b"manual edit")
                p.write_bytes(raw)
        self.output.unlink()
        self.output.symlink_to(self.original)
        self.assertIn("Conflicting preserved", self.convert(success=False))
        self.assertTrue(self.output.is_symlink())

    def test_all_preserved(self):
        self.html.write_text('<section type="preface">Only a preface.</section>')
        self.convert()
        plan = run_state.plan(str(self.temp))
        self.assertEqual(plan["translation_chunk_ids"], [])
        self.assertTrue(manifest.validate_for_merge(str(self.temp))[0])
        self.assertEqual(self.original.read_bytes(), self.output.read_bytes())

    def test_no_match_keeps_the_entire_text_translatable(self):
        self.html.write_text('<h2>Index</h2><p>A town.</p>')
        self.assertIn("1 to translate, 0 preserved", self.convert())
        self.assertFalse(self.output.exists())
        self.assertEqual(run_state.plan(str(self.temp))["translation_chunk_ids"], ["chunk0001"])

    def test_incomplete_markdown_does_not_become_a_cache(self):
        self.html.write_text('<section type="index"><p>Unclosed')
        self.convert(success=False)
        self.assertFalse((self.temp / "input.md").exists())
        self.assertFalse((self.temp / "manifest.json").exists())
