import process_guard  # noqa: F401  first, so it guards every process the tests below start
import contextlib
import io
import json
import unittest
from unittest import mock

import test_pdf_parser_preservation as parsed
import test_pdf_preservation as calibre

import convert
import manifest
import merge_and_build
import pdf_sections
import run_state


# Both readers included body text in the preface. Recreate the bilingual
# chunks and digests recorded at 7a37d3c, 30d6c1a, b681b59 and ab4d2ba.
_OLD_PREFACE = {
    1: ["# Preface", "Opening.", "Introduction", "Body text."],
    2: ["# Preface", "One winter night. The Beginning The boy looked up."],
    3: ["# Preface", "很久以前…第一章男孩抬头。"],
    4: ["# Preface", "One winter night: Chapter One begins."],
}
_OLD_DIGEST = {
    (1, None): "714f86046b1ed62c1f5a32047467ebcf7ff5215bf18caadc6c911b485c9d8f9c",
    (1, "docling"): "587c066bc67dca143c88dcdef786b1af18a64b7f1490a0e62686ac0b37d022b5",
    (2, None): "3944b5cc1d828a6c10df1e8023ef2c9ce27f1ed6ac32d66c3eba144de8312c97",
    (2, "docling"): "f6bb8b24ec6b706256303d06ad4c330e840eea8f1956fca8e7153ad0ae82b391",
    (3, None): "04ae9592f24775567ca8bd2b34d755333fc0a933ea3c6c6bb4216e255149fff1",
    (3, "docling"): "16de84734a04cff4936e6f919a002cf0130d293e42575346479145c33dec5cb4",
    (4, None): "e8dbc77c846f17d1a6befef165022846f32fedddd001cff48fd0040624591660",
    (4, "docling"): "76d116e9d5a35d41961ac53de19c30833a0dde247765a5855349dd5788a72e2c",
}


def write_old_selection(directory, book, parser, rules):
    directory.mkdir()
    first = _OLD_PREFACE[rules]
    second = ["# Chapter II", "Next."]
    (directory / "input.md").write_text("\n\n".join(first + second))
    for n, lines in enumerate((first, second), 1):
        chunk = "\n\n".join(f"<!-- tb:{n:04d}.{i:03d} -->\n{s}" for i, s in enumerate(lines, 1))
        (directory / f"chunk{n:04d}.md").write_text(chunk)
        (directory / f"output_chunk{n:04d}.md").write_text(chunk if n == 1 else "Existing translation")
    (directory / "output.md").write_text("Previous merge")
    names = ["chunk0001.md", "chunk0002.md"]
    (directory / "bilingual.json").write_text(json.dumps({"marked_chunks": names}))
    reason = ("Markdown" if parser else "PDF") + " heading and bounded section"
    plan = {"version": 1, "categories": ["preface"],
            "chunks": {"chunk0001": {"category": "preface", "reason": reason}}}
    if rules >= 2:
        plan["pdf_range_starts"] = ["chunk0001"]
    method = convert.MARKDOWN_CONVERSION_METHOD if parser else convert.CALIBRE_CONVERSION_METHOD
    with contextlib.redirect_stdout(io.StringIO()):
        convert.create_config_file(str(directory), str(book), "auto", "zh", conversion_method=method, parser=parser)
        manifest.create_manifest(str(directory), names, directory / "input.md", preservation=plan)
    full = convert.run_identity(str(book), "zh", parser)
    old = dict(full, version=7, section_rules=rules, preserve_sections=["preface"], chunk_size=6000,
               preservation_digest=_OLD_DIGEST[rules, parser])
    return old, full


class PdfCacheTests(unittest.TestCase):
    def check_old_selection(self, case, parser, rules):
        self.addCleanup(case.doCleanups)
        case.setUp()
        old, full = write_old_selection(case.temp, case.book if parser else case.source, parser, rules)
        directory = str(case.temp)
        path = case.temp / convert.SOURCE_FINGERPRINT_FILE
        option = "categories" if parser else "sections"
        path.write_text(json.dumps(old))
        with mock.patch.object(pdf_sections, "RULES_VERSION", rules):
            self.assertTrue(manifest.validate_for_merge(directory)[0])
        relabeled = dict(old, section_rules=pdf_sections.RULES_VERSION)
        for scenario, identity in (("original", old), ("missing", None), ("replaced", full),
                                   ("relabeled", relabeled), ("after cleanup", old),
                                   ("relabeled after cleanup", relabeled)):
            with self.subTest(scenario=scenario):
                if identity is None:
                    path.unlink()
                else:
                    path.write_text(json.dumps(identity))
                if scenario == "after cleanup":
                    with contextlib.redirect_stdout(io.StringIO()):
                        merge_and_build.cleanup_intermediate_files(directory)
                before = case.snapshot()
                for read in (run_state.plan, manifest.validate_for_merge, manifest.preserved_ids):
                    with self.assertRaises(ValueError, msg=read.__name__):
                        read(directory)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertFalse(merge_and_build.merge_markdown_files(directory))
                log = case.convert(success=False, **{option: ["preface"]})
                case.convert(success=False, **{option: []})
                if identity is old:
                    self.assertIn("rule version", log)
                self.assertEqual(case.snapshot(), before)
        (case.parse if parser else case.calibre).assert_not_called()

    @process_guard.needs("pandoc")
    def test_v1_calibre_selection(self):
        self.check_old_selection(calibre.PdfConversionTests(), None, 1)

    def test_v1_parser_selection(self):
        self.check_old_selection(parsed.PdfParserPreservationTests(), "docling", 1)

    @process_guard.needs("pandoc")
    def test_v2_calibre_selection(self):
        self.check_old_selection(calibre.PdfConversionTests(), None, 2)

    def test_v2_parser_selection(self):
        self.check_old_selection(parsed.PdfParserPreservationTests(), "docling", 2)

    @process_guard.needs("pandoc")
    def test_v3_calibre_selection(self):
        self.check_old_selection(calibre.PdfConversionTests(), None, 3)

    def test_v3_parser_selection(self):
        self.check_old_selection(parsed.PdfParserPreservationTests(), "docling", 3)

    @process_guard.needs("pandoc")
    def test_v4_calibre_selection(self):
        self.check_old_selection(calibre.PdfConversionTests(), None, 4)

    def test_v4_parser_selection(self):
        self.check_old_selection(parsed.PdfParserPreservationTests(), "docling", 4)

    def check_full(self, case, **options):
        self.addCleanup(case.doCleanups)
        case.setUp()
        with mock.patch.object(pdf_sections, "RULES_VERSION", 1):
            case.convert(**options)
        identity = json.loads((case.temp / convert.SOURCE_FINGERPRINT_FILE).read_bytes())
        self.assertNotIn("section_rules", identity)
        for chunk in case.temp.glob("chunk*.md"):
            (case.temp / ("output_" + chunk.name)).write_text("Translated: " + chunk.read_text())
        before = case.snapshot()
        case.convert(**options)
        self.assertTrue(manifest.validate_for_merge(str(case.temp))[0])
        self.assertEqual(case.snapshot(), before)

    @process_guard.needs("pandoc")
    def test_existing_full_calibre_translation(self):
        case = calibre.PdfConversionTests()
        self.check_full(case, sections=[])
        case.calibre.assert_called_once()

    def test_existing_full_parser_translation(self):
        case = parsed.PdfParserPreservationTests()
        self.check_full(case, categories=[])
        case.parse.assert_called_once()
