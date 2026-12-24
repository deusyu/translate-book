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
    def test_full_epub_has_its_own_fingerprint_and_diagnostics_list_all_versions(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        for ext, expected in ((".EPUB", 4), (".docx", 2), (".pdf", 2), (".md", 2)):
            book = root / ("book" + ext)
            book.write_bytes(b"Book")
            identity = convert.run_identity(str(book), "zh")
            self.assertEqual(identity["version"], expected)
            self.assertIsNone(convert._fingerprint_problem(identity))
            if expected == 4:
                self.assertIn("parser", convert._fingerprint_problem(dict(identity, parser="docling")))
        self.assertIn("2, 3, 4, 5, 6, 7, 8", convert._fingerprint_problem({"version": 17}))

    def test_formats_with_section_readers_accept_a_selection(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        for extension in (".pdf", ".docx", ".DOCX", ".md", ".MD", ".markdown", ".MARKDOWN", ".EPUB"):
            source = root / ("book" + extension)
            source.write_bytes(b"test")
            request = {"input": str(source)}
            plain = convert._check_request(request)
            self.assertEqual(plain, convert._check_request(dict(request, preserve_sections=[])))
            for bad in (None, "cover", {}, [None], [[]], ["chapter"], ["cover", 3]):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "preserve_sections"):
                    convert._check_request(dict(request, preserve_sections=bad))
            categories = ["cover", "titlepage", "copyright", "contents", "preface", "acknowledgments", "index"]
            chosen = dict(request, preserve_sections=categories[::-1] + ["index"])
            for parser in (None, *convert.PARSERS):
                if parser and extension.lower() != ".pdf":
                    with self.assertRaisesRegex(ValueError, "only reads PDF"):
                        convert._check_request(dict(chosen, parser=parser))
                    continue
                result = convert._check_request(dict(chosen, parser=parser))
                self.assertEqual(result["preserve_sections"], categories)
                self.assertEqual(convert.check_stored_request(result), result)
                for bad in ([], ["cover", "cover"], ["other"], ["index", "cover"]):
                    with self.assertRaises(ValueError):
                        convert.check_stored_request(dict(result, preserve_sections=bad))

    def test_docx_selection_has_an_independent_fingerprint(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        book = root / "book.DOCX"
        book.write_bytes(b"Book")
        identity = convert.run_identity(book, "zh", preserve_sections=["contents"], chunk_size=900)
        self.assertEqual(identity["version"], 5)
        self.assertEqual(identity["section_rules"], 2)
        self.assertEqual(identity["chunk_size"], 900)
        self.assertIsNone(convert._fingerprint_problem(identity))
        for field, value in (("parser", "docling"), ("preserve_sections", []), ("section_rules", True),
                             ("chunk_size", 0), ("preservation_digest", "invalid")):
            with self.subTest(field=field):
                self.assertIsNotNone(convert._fingerprint_problem(dict(identity, **{field: value})))
                self.assertIsNotNone(convert._fingerprint_problem({k: v for k, v in identity.items() if k != field}))

    def test_docx_selection_cannot_adopt_a_full_or_epub_split(self):
        root = Path(enter_context(self, tempfile.TemporaryDirectory()))
        book, other = root / "book.docx", root / "book.epub"
        for path in (book, other):
            path.write_bytes(b"same bytes")
        work = root / "book_temp"
        work.mkdir()
        (work / "output_chunk0001.md").write_text("Do not replace")
        (work / "config.txt").write_text("input_file=book.docx\noutput_lang=zh\n")
        selected = convert.run_identity(book, "zh", preserve_sections=["copyright"])
        full = convert.run_identity(book, "zh")
        epub = convert.run_identity(other, "zh", preserve_sections=["copyright"])
        self.assertEqual(epub["version"], 3)
        self.assertEqual(convert.check_source_cache(work, selected, book)[0], "unknown")
        # Even if the two readers have the same rules version one day, they
        # still find sections differently.
        epub["section_rules"] = selected["section_rules"]
        fingerprint = work / convert.SOURCE_FINGERPRINT_FILE
        for previous, current in ((full, selected), (selected, full), (selected, epub), (epub, selected),
                                  (dict(selected, section_rules=99), selected),
                                  (dict(selected, preserve_sections=["cover"]), selected),
                                  (dict(selected, chunk_size=700), selected)):
            with self.subTest(previous=previous["version"], current=current["version"]):
                fingerprint.write_text(json.dumps(previous))
                status, reason = convert.check_source_cache(work, current)
                self.assertEqual(status, "mismatch")
                self.assertIn("DOCX", reason)
        fingerprint.write_text(json.dumps(selected))
        self.assertEqual(convert.check_source_cache(work, selected), (None, None))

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

    def test_nested_selection_copies_only_the_eligible_inner_page(self):
        kept, pending = self.split_book(
            '<section type="titlepage"><h1>Book title</h1>'
            '<section type="copyright-page">Publisher notice</section></section>'
            '<section type="chapter"><p>The story</p></section>', "titlepage", "copyright")
        self.assertIn("Publisher notice", kept)
        self.assertNotIn("Publisher notice", pending)
        self.assertIn("Book title", pending)
        self.assertIn("The story", pending)

    def test_chinese_printed_contents_stop_at_the_first_chapter(self):
        kept, pending = self.split_book(
            '<h2>目录</h2><ol><li><a href="#a">第一章 春</a></li>'
            '<li><a href="#b">第2章 夏</a></li><li><a href="#c">第３章 秋</a></li></ol>'
            '<h2 id="a">春</h2><p>春天来了。</p><h2 id="b">夏</h2><h2 id="c">秋</h2>',
            "contents")
        for text in ("第一章", "第2章", "第３章"):
            self.assertIn(text, kept)
            self.assertNotIn(text, pending)
        self.assertNotIn("春天来了。", kept)
        self.assertIn("春天来了。", pending)

    def old_full_cache(self, draft=False):
        # Both the release and the earlier PR used version 2. The draft alone
        # protected paragraphs, and neither protected standalone containers.
        self.cache_selection()
        self.fingerprint.write_text(json.dumps(dict(json.loads(self.fingerprint.read_text()), version=2)))
        html = ('<html><body><section type="titlepage">Page title</section>'
                '<p type="titlepage">Paragraph title</p><p>Story</p></body></html>')
        self.html.write_text(html.replace('<p type="titlepage">', '<p>') if draft else html)
        md = self.temp / "input.md"
        with process_guard.library_processes("pandoc"):
            self.assertTrue(convert.convert_html_to_markdown(str(self.html), str(md), detect_page_numbers=False))
        self.html.write_text(html)
        convert._do_split_and_manifest(str(self.temp), str(md), 6000, bilingual=True)
        self.assertIn("Story", md.read_text())
        self.assertNotIn("Page title", md.read_text())
        self.assertEqual("Paragraph title" in md.read_text(), draft)
        return md

    def test_resume_full_translation_before_and_after_cleanup(self):
        md = self.old_full_cache()
        saved = {p: p.read_bytes() for p in (md, self.original, self.temp / "manifest.json")}
        self.output.write_text("Previous translation")
        self.convert()
        self.assertEqual(self.output.read_text(), "Previous translation")
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 2)
        self.assertEqual({p: p.read_bytes() for p in saved}, saved)
        # As after --cleanup with fresh Calibre HTML, but no Markdown.
        for p in self.temp.glob("*.md"):
            p.unlink()
        self.convert()
        self.assertEqual({p: p.read_bytes() for p in saved}, saved)
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 2)

    def test_rebuild_adopted_full_translation_without_an_old_fingerprint(self):
        md = self.old_full_cache()
        wanted = md.read_bytes()
        self.fingerprint.unlink()
        (self.temp / "config.txt").write_text("input_file=book.epub\noutput_lang=zh\n")
        md.unlink()
        self.original.unlink()
        self.convert()
        self.assertEqual(md.read_bytes(), wanted)
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 2)

    def test_new_full_epub_never_falls_back_to_a_reader_that_drops_titles(self):
        md = self.old_full_cache()
        self.cache_selection()
        md.unlink()
        self.original.unlink()
        self.assertIn("temp_root", self.convert(success=False))
        self.assertFalse(md.exists())
        self.assertFalse(self.original.exists())
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 4)

    def test_cleaned_new_full_epub_restores_the_title_and_the_original_split(self):
        self.cache_selection()
        self.html.write_text('<section type="titlepage">Page title</section><p>Story</p>')
        self.convert()
        md = self.temp / "input.md"
        self.assertIn("Page title", md.read_text())
        saved = {p: p.read_bytes() for p in (md, self.original, self.temp / "manifest.json")}
        for p in self.temp.glob("*.md"):
            p.unlink()
        self.convert()
        self.assertEqual({p: p.read_bytes() for p in saved}, saved)
        self.assertEqual(json.loads(self.fingerprint.read_text())["version"], 4)

    def test_rebuild_full_translation_from_the_earlier_draft(self):
        md = self.old_full_cache(draft=True)
        saved = self.original.read_bytes()
        md.unlink()
        self.original.unlink()
        self.convert()
        self.assertEqual(self.original.read_bytes(), saved)
        self.assertIn("Paragraph title", md.read_text())
        self.assertNotIn("Page title", md.read_text())

    def test_unmatched_legacy_rebuild_does_not_publish_a_wrong_input(self):
        md = self.old_full_cache()
        saved = (self.temp / "manifest.json").read_bytes()
        md.unlink()
        self.original.unlink()
        self.html.write_text("<p>Different extraction</p>")
        self.assertIn("temp_root", self.convert(success=False))
        self.assertFalse(md.exists())
        self.assertFalse(self.original.exists())
        self.assertEqual((self.temp / "manifest.json").read_bytes(), saved)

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
        for version in (1, 2):
            with self.subTest(version=version):
                old["section_rules"] = version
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
